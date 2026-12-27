# -*- coding: utf-8 -*-
# Part 03/03 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import base64
import difflib
import signal
import stat
import threading

_XML_INTER_ELEMENT = rf"(?:\s|{_XML_MISC})*"
_PARAGRAPH_OPEN_RE = re.compile(rf"<w:p(?=[\s/>]){_XML_ATTRIBUTES}>")
_PARAGRAPH_PROPERTIES_OPEN_RE = re.compile(rf"<w:pPr(?=[\s/>]){_XML_ATTRIBUTES}>")
_RUN_PROPERTIES_RE = re.compile(
    rf"<w:r(?=[\s/>]){_XML_ATTRIBUTES}(?<!/)>{_XML_INTER_ELEMENT}(?=<w:rPr(?=[\s/>]))")
_PARAGRAPH_PROPERTIES_RE = re.compile(
    rf"<w:p(?=[\s/>]){_XML_ATTRIBUTES}(?<!/)>{_XML_INTER_ELEMENT}(?=<w:pPr(?=[\s/>]))")
_PAGE_BREAK_DISABLED_RE = re.compile(r"""\sw:val\s*=\s*(?:"(?:0|false|off)"|'(?:0|false|off)')""")


def _revision_scan_text(xml: str) -> str:
    """`xml` with what a reader cannot see blanked, tracked DELETIONS kept.

    `_mask_noncontent` also blanks `<w:del>`, but a tracked deletion IS a
    revision mark the FMT-S4 counter must report. Only comments/PIs and the
    unrendered `mc:Fallback` branch are removed here, so a retired
    `<w:ins>`/`<w:proofErr>` inside `<!-- ... -->` no longer reads as live.
    """
    text = xml or ""
    if "<!--" in text or "<?" in text:
        text = _XML_MISC_SPAN_RE.sub(
            lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    if "<mc:AlternateContent" in text:
        text = _blank_spans(text, _mc_hidden_spans(text))
    return text


def _break_only_paragraph(para: str) -> bool:
    scan = _revision_scan_text(para)
    return (bool(PAGEBREAK_RE.search(scan)) and not text_of(para).strip()
            and not has_drawing(para) and not has_field(para) and not has_anchor(para)
            # OMML math is content too: `<m:t>` is invisible to text_of, so a
            # page break + display equation paragraph used to be deleted whole.
            and not has_math(para)
            # A paragraph carrying a tracked change is revision history:
            # `text_of` does not read `w:delText`, so a break-only paragraph
            # whose only other content was a tracked deletion must not be
            # spliced out (the stray-empty repair has the same guard). Run the
            # revision scan on the same comment/PI-masked copy as the break scan
            # so a commented-out <w:ins>/<w:del> is never treated as live (F32).
            and not REVISION_CONTENT_RE.search(scan))


# ---- input / output path safety -------------------------------------------
# A DOCX/PDF reader that opens ANY existing pathname blocks forever on a FIFO
# (and a writer that open()s a symlink writes its target): the guards below are
# shared by every command so the CLI reports an input error instead of hanging,
# and never follows a planted link out of the package.
def _input_file_problem(path) -> str:
    """Why `path` is not a readable regular package file, or "" when it is."""
    p = Path(path)
    try:
        if p.is_symlink():
            return "it is a symlink, not a package file"
        if not p.is_file():
            return "it is not a regular file"
        # `is_file()` says the inode is regular, not that this process may read
        # it: a mode-000 --pdf reached check_pdf() and became an FMT-S2 high row
        # in an otherwise successful scan that exited 0 (F69-20261126).
        with p.open("rb"):
            pass
    except OSError as exc:
        return f"it is not readable ({type(exc).__name__}: {exc})"
    return ""


def _non_regular_paths(paths) -> list:
    """The CALLER-named paths that are neither a directory nor a regular file."""
    out = []
    for raw in paths:
        p = Path(raw)
        try:
            if p.exists() and not p.is_dir() and (p.is_symlink() or not p.is_file()):
                out.append(p)
        except OSError:
            out.append(p)
    return out


def _output_path_problem(out, protected=(), protected_dirs=()) -> str:
    """Why `out` must not be written, or "" when the destination is safe.

    Hazards the direct writers missed: a destination that is a symlink (the
    open()/copy2() followed it and overwrote the linked file outside the
    package), a destination naming one of the command's INPUT documents or an
    existing file inside a directory INPUT (`scan pkg --json pkg/README.md`).
    A fresh report file inside the input directory stays allowed.
    """
    o = Path(out)
    try:
        if o.is_symlink():
            return "it is a symlink; refusing to write through it"
    except OSError:
        pass
    try:
        if o.is_dir():
            # write_json() publishes through os.replace(tmp, out); a directory
            # destination raised an uncaught IsADirectoryError and every --json
            # command died with a traceback instead of its documented exit 2.
            return "it is a directory, not a report file"
    except OSError:
        pass
    # The destination itself is checked above; a SYMLINKED PARENT escapes just
    # as effectively because `mkdir`/`mkstemp(dir=...)` follow it (F63). Refuse
    # any symlinked path component.
    for _anc in (o.parent, *o.parent.parents):
        try:
            if _anc.is_symlink():
                return f"a parent directory ({_anc}) is a symlink; refusing to write through it"
        except OSError:
            continue
    try:
        o_real = o.resolve()
    except OSError:
        return ""
    for item in protected:
        if item is None:
            continue
        try:
            if Path(item).resolve() == o_real:
                return f"it is the input file {item}"
        except OSError:
            continue
    for item in protected_dirs:
        if item is None:
            continue
        try:
            _dir_real = Path(item).resolve()
        except OSError:
            continue
        if (o_real == _dir_real or _dir_real in o_real.parents) and o_real.exists():
            return f"it is an existing file inside the input directory {item}"
    return ""


def _atomic_write_bytes(out, data: bytes) -> None:
    """Write `data` through an exclusive sibling, then os.replace() it.

    The temp owns the name (`mkstemp`), so a pre-planted symlink at `out` is
    replaced, never followed, and a crash cannot leave truncated bytes.
    """
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{out.name}.", suffix=".tmp",
                                dir=str(out.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(name, out)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


def _atomic_write_text(out, text: str, encoding: str = "utf-8") -> None:
    _atomic_write_bytes(out, str(text).encode(encoding))


def _write_report(path, obj, protected=(), protected_dirs=()) -> str:
    """write_json() with the report-vs-input guard; returns an error or ""."""
    problem = _output_path_problem(path, protected, protected_dirs)
    if problem:
        return problem
    try:
        write_json(path, obj)
    except OSError as exc:
        # A destination that becomes unwritable between the check and the write
        # (a directory, a read-only parent) is an input/output error the CLI
        # reports with exit 2, not a traceback out of main().
        return f"{type(exc).__name__}: {exc}"
    return ""


def _reference_para_flags(paras: list) -> list:
    """Which paragraphs are reference-list entries, for BOTH scan and fix.

    `para_style(...) == "Bibliography"` is the Word-native marker, but
    `apply_word_template` remaps style ids by NAME: a restyled package carries
    its reference list under another id. When no paragraph uses the literal id
    and the document HAS an explicit bibliography heading, the numbered entries
    under it are the list (the same structural primitive FMT-Z2/step 9 use).
    Every reference-sensitive rule must share this definition or scan and fix
    disagree on the same document.
    """
    flags = [para_style(p[2]) == "Bibliography" for p in paras]
    if paras and not any(flags):
        texts = [text_of(p[2]) for p in paras]
        start = _bibliography_entry_start(texts)
        if start > 0:
            # Bound the fallback to the CONTIGUOUS numbered run after the
            # heading: a numbered appendix/methods list after the references is
            # not a reference entry (F055).
            end = len(texts)
            for i in range(start + 1, len(texts)):
                t = str(texts[i] or "")
                if not t.strip():
                    continue
                if not NUMBERED_BIB_ENTRY_START_RE.match(t):
                    end = i
                    break
            flags = [bool(flags[i])
                     or (start <= i < end
                         and bool(NUMBERED_BIB_ENTRY_START_RE.match(
                             str(texts[i] or ""))))
                     for i in range(len(flags))]
    return flags


def _fill_missing_row_tiers(rows) -> None:
    """The FORMAT_SCAN row contract: EVERY row carries a `tier`.

    Most producers set it through `row()`/`tier_of`, but three direct appends
    (the emphasis rows, the unreadable-package FMT-X1 row and the FMT-T8h gap
    row) omitted it, so a consumer that read `row["tier"]` hit KeyError or
    misclassified a finding-tier row as advisory. Normalise once per completed
    row list rather than trusting every future append site.
    """
    for r in rows:
        if "tier" not in r:
            r["tier"] = tier_of(str(r.get("rule") or ""))


def _paragraph_bold_mask(para: str, styles: dict) -> list | None:
    """Per-character effective bold state of `para`'s text, or None.

    The mask is read through `run_is_bold` (direct rPr > character style >
    paragraph style > defaults), so a caption whose label is bold via a style
    and one whose label is bold via direct `w:b` are both seen. The offset
    model is the same `runs()`/`text_of()` pair every other scan uses; a
    paragraph whose run texts do not reconstruct its text is left unanalysed
    rather than guessed at.
    """
    runs_info = runs(para)
    if sum(len(text_of(r[2])) for r in runs_info) != len(text_of(para)):
        return None
    style = _para_style(para)
    mask = []
    for _r0, _r1, run in runs_info:
        mask.extend([run_is_bold(styles, style, run)] * len(text_of(run)))
    return mask


def caption_body_bold_fraction(para: str, styles: dict) -> float | None:
    """Fraction of a caption's BODY that is effectively bold, or None.

    The label (`Fig. 1 |`, `Figure S1.`, `Table 3 ...`) is deliberately
    excluded: journals commonly set it bold while the legend body is roman.
    A caption with no body, or whose paragraph text cannot be reconstructed
    from its runs, has no measurement.
    """
    text = text_of(para)
    m = FIGURE_CAPTION_RE.match(text) or TABLE_CAPTION_RE.match(text)
    if m is None:
        return None
    mask = _paragraph_bold_mask(para, styles)
    if mask is None:
        return None
    body = mask[m.end():]
    if len(body) < 20:
        return None
    return sum(1 for b in body if b) / len(body)


def _caption_field_run_flags(para: str) -> list:
    """One bool per `runs(para)` run: does it belong to a live field?

    A caption may carry a Zotero citation field (Fig. 1 does). The field's
    cached result is visible text but the whole begin -> instrText -> separate
    -> result -> end sequence is owned by Word/Zotero; a formatting repair must
    carry it byte-for-byte rather than rewrite its result run. The state
    machine follows the field depth through the runs' own fldChar records and
    adds the single-element `w:fldSimple` form from `field_ranges`.
    """
    flags, depth = [], 0
    runs_info = runs(para)
    for _r0, _r1, run in runs_info:
        in_field = depth > 0 or bool(re.search(
            r"fldCharType\s*=\s*[\"']begin[\"']", run))
        flags.append(in_field)
        depth += len(re.findall(r"fldCharType\s*=\s*[\"']begin[\"']", run))
        depth -= len(re.findall(r"fldCharType\s*=\s*[\"']end[\"']", run))
        if depth < 0:
            depth = 0
    if "<w:fldSimple" in para:
        spans = [(start, end) for start, end, _instr in field_ranges(para)]
        if spans:
            for k, (r0, r1, _run) in enumerate(runs_info):
                if any(start < r1 and r0 < end for start, end in spans):
                    flags[k] = True
    return flags


def caption_spacing_value_rows(paras: list, blocks: list, doc: str, row) -> None:
    """FMT-T10j: caption siblings carry different direct line/paragraph spacing.

    FMT-T2a/T2b only compare a caption with the venue policy; when the policy
    records no caption spacing they say nothing, even if one of five legends is
    rendered at a different line spacing. Compare the direct spacing values
    across the captions of one area, so an uneven caption family is still
    visible to the guided review.
    """
    for area_kind in ("figure", "table"):
        members = [b["label"] for b in blocks if b["in_area"] and b["kind"] == area_kind]
        if len(members) < 2:
            continue
        valued = []
        for i in members:
            el = child_elem(ppr_of(paras[i][2]), "spacing")
            valued.append((i, _direct_paragraph_value_sig(el)))
        seen = Counter(sig for _i, sig in valued)
        if len(seen) < 2:
            continue
        majority, count = seen.most_common(1)[0]
        if count * 2 <= len(valued):
            continue
        for i, sig in valued:
            if sig == majority:
                continue
            row("FMT-T10j", "low", f"p{i}",
                (f"{area_kind} caption p{i} carries direct line/paragraph spacing "
                 f"{sig!r} while {count} of {len(valued)} captions in this area use "
                 f"{majority!r}"),
                ("one caption family must render with one direct spacing value; the "
                 "venue policy/template owns it, otherwise follow the sibling majority"))


def caption_weight_rows(paras: list, styles: dict, blocks: list, doc: str,
                        row) -> None:
    """FMT-T2e: a caption body carries its bold label's weight.

    A caption label is commonly bold while its legend is roman; when an edit
    flattens the paragraph and gives every replacement run the first run's
    `w:rPr`, the label's bold spreads over the entire legend. Report it against
    the AREA's own convention (the majority of sibling captions): a caption
    whose body is effectively all bold while the majority keeps a roman body.
    A venue that sets captions entirely bold has no roman majority and reports
    nothing, and a single isolated caption has no sibling convention to follow.
    """
    for area_kind in ("figure", "table"):
        members = [b["label"] for b in blocks if b.get("in_area") and b["kind"] == area_kind]
        if len(members) < 2:
            continue
        measured = []
        for i in members:
            frac = caption_body_bold_fraction(paras[i][2], styles)
            if frac is not None:
                measured.append((i, frac))
        if len(measured) < 2:
            continue
        normal = [i for i, frac in measured if frac < 0.5]
        if len(normal) * 2 <= len(measured):
            continue
        for i, frac in measured:
            if frac < 0.9:
                continue
            row("FMT-T2e", "medium", f"p{i}",
                (f"the {area_kind} caption {text_of(paras[i][2]).strip()[:50]!r} carries its "
                 f"bold label weight on {frac:.0%} of its body while {len(normal)} of "
                 f"{len(measured)} sibling captions keep a roman body"),
                ("restore the caption body's base run formatting and keep the bold on the "
                 "label (and any deliberate panel/term emphasis); never apply the first "
                 "run's bold rPr to the whole legend"),
                fix="editorial")


def analyse_document(xml: str, styles: dict, policy: dict, doc: str,
                     sizes: dict = None, rels: dict = None) -> dict:
    rows = []
    paras = paragraphs(xml)
    franges = field_ranges(xml)

    def row(rule, severity, location, evidence, detail, protected=False, fix=None):
        # A finding inside a Zotero field is reported, never silently edited --
        # the fix kind has to say so, or the fixer's "all mechanical findings
        # resolved" verification would fail on a row it is not allowed to touch.
        # `fix` overrides the rule's default: a caption block the merge must
        # refuse (a field or an image inside it) is an editorial row even though
        # the rule is mechanical for the blocks the fixer can merge.
        fix = fix or _fix_kind(rule, policy)
        if protected and fix == "mechanical":
            fix = "style-field"
        rows.append({"rule": rule, "severity": severity, "document": doc, "location": location,
                     "evidence": evidence, "detail": detail,
                     "fix": fix, "protected": protected, "tier": tier_of(rule)})

    title_block_end = None
    for idx, (_, _, para) in enumerate(paras):
        if re.match(r"^\s*(abstract|summary)\s*:?\s*$", text_of(para), re.I):
            title_block_end = idx
            break

    # ---- structural -----------------------------------------------------------
    # The fixer refuses an in-table paragraph by design (deleting a cell's only
    # paragraph makes Word report a corrupt file). The scanner must not file a
    # mechanical FMT-S1 row it knows the fixer will refuse: one in-table page
    # break otherwise made the whole document's fix verify as failed and threw
    # away every other repair.
    in_table = _table_paragraph_indices(xml, paras)
    in_text_box = _text_box_paragraph_indices(xml, paras)
    for idx, (p0, p1, para) in enumerate(paras):
        text = text_of(para)
        if idx not in in_text_box and _break_only_paragraph(para):
            # In a table cell the fixer cannot move/delete the paragraph (that
            # would leave an empty `<w:tc>`); report the defect as manual rather
            # than filing a mechanical row the fixer refuses by design. A
            # section-ending paragraph is likewise the boundary itself: deleting
            # it destroys the section, so it is manual too (the fixer skips it).
            row("FMT-S1", "high", f"p{idx}", "empty paragraph holding a page break",
                "break-only paragraphs render as a blank page (or a stray empty line); delete it "
                "and put w:pageBreakBefore on the paragraph that should start the page",
                fix=("manual" if idx in in_table or "<w:sectPr" in para else None))
        ppr = ppr_of(para)
        style = ppr_style(ppr)
        if _style_kind(style):
            if policy["heading_keep_with_next"] and not is_on(ppr, "keepNext"):
                row("FMT-T3a", "medium", f"p{idx}", f"heading {text[:40]!r} has no keepNext",
                    "headings can be orphaned at the bottom of a page; add keepNext + keepLines")
            direct = {elem_val(rpr_of(r[2]), "sz") for r in runs(para)
                      if text_of(r[2]).strip() and elem_val(rpr_of(r[2]), "sz")}
            want = style_sz(styles, style)
            if want and direct and any(s != want for s in direct):
                row("FMT-T3b", "medium", f"p{idx}",
                    f"heading runs sz={sorted(direct)} vs style {style} sz={want}",
                    "direct run sizes contradict the heading style definition")

    # Stray empty paragraphs: template-prescribed blanks (the front-matter spacer
    # above the title, a slot the journal's own template carries) are exempt; a
    # blank attached to a heading is FMT-S8, a run beyond the cap is FMT-S6.
    rows.extend(stray_empty_paragraph_rows(paras, policy, doc, xml))

    # ---- legends / captions ---------------------------------------------------
    # The unit is the caption BLOCK: a label ("Fig. 2 | ...", "Figure S1. ...",
    # "Table 3 ...") plus the paragraphs that continue it. A caption is ONE
    # paragraph (FMT-T2c) and every paragraph of one caption carries the
    # caption's spacing (FMT-T2a/T2b): a continuation left without direct
    # spacing inherits the document default and renders 1.5-spaced beside a
    # single-spaced caption -- the 2026-10-14 packages' Fig. 3 defect. Blocks
    # are read inside the venue's own display areas (see
    # `caption_block_ranges`); a figure label outside one still gets its own
    # spacing rows, exactly as before.
    areas = display_area_kinds(paras)
    blocks = caption_block_ranges(paras, areas, container_spans(xml), xml=xml)
    legend_rows = []
    for b in blocks:
        members = [b["label"]] + (b["continuations"] if b["in_area"] else [])
        for m in members:
            legend_rows.append((m, b))
    in_blocks = {m for m, _ in legend_rows}
    for i, (_, _, p) in enumerate(paras):
        if LEGEND_RE.match(text_of(p)) and i not in in_blocks:
            legend_rows.append((i, None))
    legend_idx = sorted({m for m, _ in legend_rows})
    for i, b in sorted(legend_rows):
        para = paras[i][2]
        if b is not None and i != b["label"]:
            what = (f"continuation paragraph of the {b['kind']} caption "
                    f"{text_of(paras[b['label']][2]).strip()[:40]!r} (p{b['label']})")
        elif b is not None:
            what = f"{b['kind']} caption {text_of(para).strip()[:40]!r}"
        else:
            what = f"legend {text_of(para).strip()[:40]!r}"
        sp = child_elem(ppr_of(para), "spacing")
        line, before, after = attr(sp, "line"), attr(sp, "before"), attr(sp, "after")
        if int(policy.get("caption_line") or 0) and line != str(policy["caption_line"]):
            row("FMT-T2a", "medium", f"p{i}",
                f"{what} line spacing {line or 'inherit'} != {policy['caption_line']} "
                f"(single)",
                "a caption is single-spaced: a continuation left at the body's own "
                "spacing renders one caption at two line spacings")
        if int(policy.get("caption_space") or 0) and (
                before != str(policy["caption_space"]) or after != str(policy["caption_space"])):
            row("FMT-T2b", "low", f"p{i}",
                f"{what} spacing before={before} after={after} != "
                f"{policy['caption_space']}",
                "legend paragraph spacing differs between captions")
    for b in blocks:
        if not (b["in_area"] and b["continuations"]):
            continue
        conts = ", ".join(f"p{c}" for c in b["continuations"][:4])
        if len(b["continuations"]) > 4:
            conts += f", +{len(b['continuations']) - 4} more"
        row("FMT-T2c", "medium", f"p{b['label']}",
            f"the {b['kind']} caption {text_of(paras[b['label']][2]).strip()[:50]!r} "
            f"continues in {len(b['continuations'])} more paragraph(s) ({conts})",
            "a caption is one paragraph: merge the continuation paragraph(s) into the "
            "caption so the legend renders (and is read) as one block",
            fix=None if b.get("mergeable") else "editorial")
    # One caption family, one paragraph style: a caption that carries a
    # different style from the majority of its siblings in the same area (a
    # front-matter 'Author List' style on the first supplementary legend, say)
    # renders differently from every other caption. A tie reports nothing --
    # there is no majority to follow.
    for area_kind in ("figure", "table"):
        members = [b["label"] for b in blocks if b["in_area"] and b["kind"] == area_kind]
        if len(members) < 2:
            continue
        seen = Counter(_para_style(paras[i][2]) for i in members)
        if len(seen) < 2:
            continue
        majority, count = seen.most_common(1)[0]
        if count * 2 <= len(members):
            continue
        for i in members:
            style = _para_style(paras[i][2])
            if style == majority:
                continue
            row("FMT-T2d", "low", f"p{i}",
                f"the {area_kind} caption {text_of(paras[i][2]).strip()[:50]!r} carries "
                f"paragraph style {style or '(body)'!r} while {count} of "
                f"{len(members)} captions in this area use "
                f"{majority or '(body)'!r}",
                "one caption family, one paragraph style: align the minority with its "
                "siblings")

    # One caption family, one WEIGHT convention: a label may be bold while its
    # legend body is roman. A flattened rewrite that copies the first text
    # run's bold rPr over the whole paragraph turns the legend bold; report it
    # against the area's sibling captions (the 2026-12-19 CNB Figs. 1-2 bug).
    caption_weight_rows(paras, styles, blocks, doc, row)
    caption_spacing_value_rows(paras, blocks, doc, row)

    # ---- italics / journal emphasis -------------------------------------------
    # What is italic is decided by the FULL style precedence (direct rPr >
    # character style > paragraph style > document defaults). Reading only the
    # run's own `<w:i/>` misses an italic that lives in a character style such as
    # Word's "Emphasis" -- on a real cover letter that made "Nature
    # Biotechnology" italic in one sentence, roman in the next, and looked clean
    # to this scanner.
    policy_j = policy["journal_italics"]
    # ONE reference-list definition (with the template-restyle fallback) for
    # every reference-sensitive rule below: testing the literal "Bibliography"
    # id made a restyled list look like prose, de-italicised its journal titles
    # and left mechanical rows the fixer refused.
    ref_flags = _reference_para_flags(paras)
    # Character/word/sentence formatting accidents at every scale, and a whole
    # paragraph's base character formatting drifting from its style siblings:
    # both are seeded here so M20/guided-review can dispose the full inventory,
    # not only the four caption/heading classes the earlier scan knew.
    formatting_island_rows(paras, styles, doc, row, ref_flags)
    paragraph_format_drift_rows(paras, styles, doc, row, ref_flags, in_table,
                                in_text_box, title_block_end)
    paragraph_font_size_style_rows(paras, styles, doc, row, in_table, in_text_box,
                                   title_block_end)
    journal_regions = defaultdict(lambda: defaultdict(lambda: {True: [], False: []}))
    for idx, (p0, p1, para) in enumerate(paras):
        text = text_of(para)
        style = para_style(para)
        analysis = journal_emphasis_runs(styles, style, para)
        region = "refs" if ref_flags[idx] else "prose"
        for r0, r1, run in runs(para):
            rtext = text_of(run)
            if not rtext.strip() or not run_is_italic(styles, style, run):
                continue
            field = in_field(franges, p0 + r0)
            protect = bool(field)
            if title_block_end is not None and idx < title_block_end \
                    and re.search(r"@|Correspondence|ORCID", text, re.I):
                row("FMT-T6a", "medium", f"p{idx}",
                    f"italic run in the title/correspondence block: {rtext[:50]!r}",
                    "the correspondence and affiliation blocks must be roman"
                    + (f" (Zotero field: {field})" if field else ""), protected=protect)
            if ref_flags[idx] and re.search(r"\bet\s+al\.", rtext):
                row("FMT-T6b", "medium", f"p{idx}", f"italic 'et al.' in a reference: {rtext[:40]!r}",
                    "only the journal title is italic in a reference"
                    + (f" (Zotero field: {field})" if field else ""), protected=protect)
        for r0, _r1, run, names in analysis["italic"]:
            field_here = in_field(franges, p0 + r0)
            journal_regions[region][names[0].lower()][True].append((idx, field_here))
            if region == "prose" and policy_j in ("refs-only", "off"):
                row("FMT-T6c", "low", f"p{idx}",
                    f"italic journal name outside the reference list: {', '.join(names)!r}",
                    "policy: journal titles are italic only in the reference list"
                    + (f" (Zotero field: {field_here})" if field_here else ""),
                    protected=bool(field_here))
        for r0, _r1, run, names in analysis["roman"]:
            field_here = in_field(franges, p0 + r0)
            journal_regions[region][names[0].lower()][False].append((idx, field_here))
            # Only a run that IS the journal title is auto-fixable: italicising a
            # run that also carries the volume and page numbers would rewrite more
            # than the title (the mixed-treatment row T6e still reports it).
            if (((region == "refs" and policy_j in ("refs-only", "everywhere"))
                 or (region == "prose" and policy_j == "everywhere"))
                    and all(_title_only(text_of(run), n) for n in names)):
                row("FMT-T6g", "low", f"p{idx}",
                    f"roman journal title where the policy asks for italics: "
                    f"{', '.join(names)!r}",
                    "policy: journal titles are italic in the reference list"
                    + (" and in the body text" if region == "prose" else "")
                    + (f" (Zotero field: {field_here})" if field_here else ""),
                    protected=bool(field_here))
        for r0, _r1, _run, extra, name in analysis["continuation"]:
            field_here = in_field(franges, p0 + r0)
            # Prose only: a reference list legitimately emphasises a title that
            # contains several capitalised words (see _has_lowercase_word).
            if region != "prose":
                continue
            row("FMT-T6f", "medium", f"p{idx}",
                f"emphasis continues past the journal title ({name!r}): {extra[:40]!r}",
                "only the journal title itself may be emphasised; the surrounding "
                "words are ordinary prose"
                + (f" (Zotero field: {field_here})" if field_here else ""),
                protected=bool(field_here))
    for region, by_name in journal_regions.items():
        for name, seen in by_name.items():
            if seen[True] and seen[False]:
                paras_i = ", ".join(str(i) for i, _f in seen[True][:4])
                paras_r = ", ".join(str(i) for i, _f in seen[False][:4])
                any_field = any(f for _i, f in seen[True] + seen[False])
                row("FMT-T6e", "medium", f"{region}: {name}",
                    f"'{name}' is formatted italic in {len(seen[True])} place(s) "
                    f"(para {paras_i}) and roman in {len(seen[False])} place(s) "
                    f"(para {paras_r})",
                    "the same journal name must carry ONE treatment throughout a region "
                    "(the reference list italicises journal titles; body text does not)"
                    + (" (partly inside a Zotero field)" if any_field else ""),
                    protected=any_field)

    for i, (p0, p1, p) in enumerate(paras):
        if not ref_flags[i]:
            continue
        text = text_of(p)
        style = para_style(p)
        ital = [text_of(r[2]) for r in runs(p)
                if text_of(r[2]).strip() and run_is_italic(styles, style, r[2])]
        # Probe EVERY run, not the paragraph's opening `<w:p>` offset: a complex
        # Zotero bibliography field BEGINS in its first entry paragraph, so the
        # `fldChar begin` lies AFTER p0 and `in_field(franges, p0)` reported the
        # first entry unprotected while later entries were protected (F032).
        # The rest of the file already takes a RUN offset (p0 + r0).
        field = ""
        for _r0, _r1, _run in runs(p):
            field = in_field(franges, p0 + _r0)
            if field:
                break
        # "No italic run" is not "no italic JOURNAL TITLE": a book/report/thesis
        # entry has no journal title to italicize. Only an ARTICLE-like entry --
        # one whose remaining text carries a volume/page locator (a digit that
        # is not the parenthetical year) -- is asked for an italic journal title.
        entry_tail = re.sub(r"\(\d{4}[a-z]?\)", "", text, count=1)
        if re.search(r"\d", entry_tail) and not ital:
            row("FMT-T6d", "medium", f"p{i}", f"reference with no italic journal title: {text[:60]!r}",
                "an article reference must italicize the journal title"
                + (f" (Zotero field: {field})" if field else ""), protected=bool(field))

    # ---- URLs / emails --------------------------------------------------------
    treatments = defaultdict(set)
    for idx, (_, _, para) in enumerate(paras):
        # A hyperlink is a run CONTAINER: `"<w:hyperlink" in para` classified
        # every URL run in a mixed paragraph as a link, so a plain URL beside a
        # hyperlinked one never produced the FMT-T7a mixed-treatment row.
        link_spans = [(m.start(), m.end()) for m in
                      re.finditer(r"<w:hyperlink\b[^>]*>.*?</w:hyperlink\s*>", para, re.S)]
        for r0, r1, run in runs(para):
            rtext = text_of(run)
            if not URL_RE.search(rtext):
                continue
            in_link = any(a <= r0 < b for a, b in link_spans)
            opening = _RUN_PROPERTIES_RE.match(run)
            rpr = rpr_of(run[opening.end():]) if opening else None
            t = ("link" if in_link else "plain",
                 elem_val(rpr, "rStyle") or "-",
                 elem_val(rpr, "color") or "-",
                 # `w:u w:val="none"` is an EXPLICIT "not underlined": it renders
                 # exactly like no `w:u` at all, so counting it as underlined made
                 # a document that mixes both spellings report mixed treatments.
                 "u" if is_on(rpr, "u") else "-",
                 "i" if is_on(rpr, "i") else "-")
            for m in URL_RE.finditer(rtext):
                treatments[m.group(0)].add(t)
    for u, ts in list(treatments.items()):
        if len(ts) > 1:
            row("FMT-T7a", "medium", "document", f"URL {u[:60]!r} rendered {len(ts)} different ways",
                "the same URL is hyperlinked in one place and plain text in another")
    shapes = {(t[0], t[1] != "-", t[2] != "-", t[3] != "-", t[4] != "-")
              for ts in treatments.values() for t in ts}
    if len(shapes) > 1:
        detail = "; ".join(sorted(f"{t}" for t in
                                  {t for ts in treatments.values() for t in ts}))
        row("FMT-T7b", "medium", "document", f"mixed URL/email treatments: {detail}",
            "pick one treatment (plain black, or one link colour/underline) everywhere")

    # ---- text hygiene ---------------------------------------------------------
    doc_field_results = _field_result_spans(xml)
    full = "\n".join(text_of(p[2]) for p in paras)
    n_straight, n_curly = len(STRAIGHT_RE.findall(full)), len(CURLY_RE.findall(full))
    # A quote that sits in a live field RESULT cannot be normalized by this
    # tool (Word/Zotero regenerate the result; rewriting it would change what
    # the citation shows and the live-field fence rejects the repair). Counting
    # such a quote as a MECHANICAL FMT-T1 row made the documented fixer unable
    # to clear its own row, with no `error` explaining why (F026): the row is
    # field-protected (style-field under a normalizing policy) instead.
    _field_quote_paras = 0
    if n_straight and n_curly:
        for _p0, _p1, _para in paras:
            _spans = field_result_text_ranges(_para, doc_field_results, _p0)
            if not _spans:
                continue
            _ptext = text_of(_para)
            if any(any(a <= m.start() < b for a, b in _spans)
                   for m in re.finditer(r"[\"'\u2018\u2019\u201c\u201d]", _ptext)):
                _field_quote_paras += 1
    if n_straight and n_curly:
        row("FMT-T1", "medium", "document",
            f"mixed quotation marks: {n_straight} straight vs {n_curly} curly"
            + (f" ({_field_quote_paras} paragraph(s) hold a quote inside a live "
               f"Zotero field result)" if _field_quote_paras else ""),
            "use one apostrophe/quote style throughout"
            + ("; a field result's quotation style comes from the CSL style, "
               "not from the document's runs" if _field_quote_paras else ""),
            protected=bool(_field_quote_paras))
    # A spaced em dash (or any punctuation-only token) is not a word: counting
    # it in the denominator understated the very density being measured (F52).
    words = max(1, sum(1 for _tok in re.findall(r"\S+", full)
                       if re.search(r"[A-Za-z0-9]", _tok)))
    em = full.count(EM)
    density = em * 1000.0 / words
    if density > policy["max_em_dashes_per_1000"]:
        ctx = [full[max(0, m.start() - 35):m.start() + 20] for m in list(re.finditer(EM, full))[:3]]
        row("FMT-P1", "medium", "document",
            f"{em} em-dashes = {density:.1f} per 1000 words (cap {policy['max_em_dashes_per_1000']})",
            "over-used em-dashes: rewrite parenthetical dashes as commas/parentheses. e.g. "
            + " | ".join(ctx))
    spaced = len(re.findall(r"\s-\s", full))
    if spaced:
        row("FMT-P2", "low", "document", f"{spaced} spaced hyphen(s) used as a dash",
            "use a comma or a spaced en-dash instead of ' - '")
    # Per-instance text hygiene: FMT-P4 (a space at a line edge) and FMT-G1 (a
    # doubled article/preposition) are mechanical and the fixer applies them;
    # FMT-P3 (doubled spaces, bracket spacing, zero-width marks), FMT-G2
    # (possible lowercase sentence start) and FMT-G3 (missing space after
    # punctuation) are reported for the editing arms.
    is_ref_para = ref_flags
    field_result_text = [field_result_text_ranges(p[2], doc_field_results, p[0])
                         for p in paras]
    rows.extend(hygiene_rows(paras, is_ref_para, doc, protected=field_result_text))
    rows.extend(capitalization_rows(paras, is_ref_para, doc))
    # Fonts, paragraph formatting and heading levels: the copy-editor classes
    # the editing arms align (FMT-T10a..e; report-only, like the text rules).
    rows.extend(style_convention_rows(paras, styles, doc))
    # Embedded-image geometry: a figure rescaled without its own aspect ratio.
    if sizes is not None:
        geo_rows, _geo_fixes = drawing_geometry_rows(xml, rels or {}, sizes, doc, policy)
        rows.extend(geo_rows)

    # ---- header / title page / tracked changes --------------------------------
    first_sect = first_section_props(xml)
    if first_sect and re.search(r"<w:headerReference", first_sect) \
            and not is_on(first_sect, "titlePg") \
            and policy["title_page_header"] == "suppress":
        row("FMT-S3", "low", "document", "the running head is printed on the title page",
            "add w:titlePg to the section properties so page 1 carries no header")
    # A revision mark the reader cannot see (inside an XML comment, or in the
    # unrendered mc:Fallback branch) is not a live tracked change; count the
    # visible part. `w:del` itself stays visible to the counter (see
    # `_revision_scan_text`).
    revision_text = _revision_scan_text(xml)
    n_ins = len(re.findall(r"<w:ins(?=[\s/>])", revision_text))
    n_del = len(re.findall(r"<w:del(?=[\s/>])", revision_text))
    n_other_rev = len(OTHER_REVISION_MARK_RE.findall(revision_text))
    if n_ins or n_del or n_other_rev:
        other = f" / {n_other_rev} other revision mark(s)" if n_other_rev else ""
        row("FMT-S4", "high", "document",
            f"tracked changes present: {n_ins} ins / {n_del} del{other}",
            "a final package must not carry revision marks; accept or reject them first")
    n_proof = len(PROOFERR_RE.findall(revision_text))
    if n_proof:
        row("FMT-S5", "low", "document", f"{n_proof} proofing marker(s) (w:proofErr)",
            "the file was last saved with unaccepted spelling/grammar marks")
    # A literal tab is a run-level `<w:tab/>` or a TAB character in the text.
    # `<w:tab w:val=".." w:pos=".."/>` inside `<w:pPr><w:tabs>` DEFINES a tab
    # stop -- counting it reported "1 literal tab character" on paragraphs that
    # carry no tab at all (the `<w:tab[^>]*/>` regex cannot tell them apart).
    n_tabs, _tab_depth = 0, 0
    # The close tag is matched with optional whitespace: an exact `</w:tabs>`
    # left `_tab_depth` stuck at 1 after a legal `</w:tabs >`, so every later
    # run-level `<w:tab/>` was misread as a tab-stop DEFINITION.
    for _tok in re.finditer(r"<w:tabs(?=[\s/>])[^>]*>|</w:tabs\s*>|<w:tab(?=[\s/>])[^>]*/>",
                            _mask_noncontent(xml)):
        _raw = _tok.group(0)
        if _raw.startswith("</"):
            _tab_depth = max(0, _tab_depth - 1)
        elif _raw.startswith("<w:tabs"):
            _tab_depth += 0 if _raw.endswith("/>") else 1
        elif not _tab_depth:
            n_tabs += 1
    n_tabs += full.count("\t")
    if n_tabs:
        row("FMT-S7", "low", "document", f"{n_tabs} literal tab character(s)",
            "tabs used for layout; prefer paragraph indentation/spacing")

    # ---- text-level style & consistency (FMT-T8a..FMT-T8e) --------------------
    # Citation formats, nested parentheses, redundant repetition and term variants
    # are document-TEXT problems: they are read from the paragraph text so the same
    # rules can also run over the LaTeX/markdown sources (paper_refine_pipeline scans those).
    para_texts = [text_of(p[2]) for p in paras]
    # The reference-SHAPE rules must survive a venue template that remaps style
    # ids by NAME (apply_word_template rewrites them): a package restyled that
    # way carries its reference list under another style id and every FMT-R
    # rule switched off silently. `_reference_para_flags` is the ONE predicate
    # (literal id, else the numbered entries under an explicit bibliography
    # heading) that scan, hygiene and the fixer all use.
    para_is_ref = ref_flags
    para_is_ref_rows = ref_flags
    para_is_head = [bool(_style_kind(para_style(p[2])))
                    for p in paras]
    # A caption/legend paragraph is not a display-item CALL-OUT: the ordering
    # rule below (FMT-O1) reads the prose, so the caption blocks are excluded the
    # same way the length scan excludes them from the main text.
    para_is_caption = [bool(TABLE_CAPTION_RE.match(t) or FIGURE_CAPTION_RE.match(t)
                            or TABLE_CAPTION_BARE_RE.match(t)
                            or FIGURE_CAPTION_BARE_RE.match(t))
                       for t in para_texts]
    # Table-cell and text-box paragraphs are not narrative paragraphs: the
    # one-sentence rule (FMT-T9k) reads prose, and a cell holding a description
    # is a table's cell however many words it carries.
    _containers = container_spans(xml)
    para_in_container = [any(a <= paras[i][0] < b for a, b in _containers)
                         for i in range(len(paras))]
    para_in_area = [bool(x) for x in display_area_kinds(paras)]
    # Reference-entry shape (FMT-R1..R5), glued front matter (FMT-X2),
    # publisher leftovers (FMT-L1) and the availability statements (FMT-AV1/A2)
    # are RETRIEVABILITY/HYGIENE classes: they hold wherever the text appears
    # (a supplementary file carries its own reference list and availability
    # note, a cover letter can carry another publisher's boilerplate), so they
    # run on every document the package scan opens.
    for r in reference_entry_rows(para_texts, para_is_ref_rows, policy,
                                  field_ranges=field_result_text):
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": r["location"], "evidence": r["evidence"],
                     "detail": r["detail"], "fix": r.get("fix") or _fix_kind(r["rule"], policy),
                     "protected": bool(r.get("protected")),
                     "tier": tier_of(r["rule"])})
    for r in correspondence_glue_rows(para_texts, para_is_ref):
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": r["location"], "evidence": r["evidence"],
                     "detail": r["detail"], "fix": _fix_kind(r["rule"], policy),
                     "protected": False, "tier": tier_of(r["rule"])})
    for r in leftover_phrase_rows(para_texts, policy.get("leftover_phrases"),
                                  para_is_ref):
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": r["location"], "evidence": r["evidence"],
                     "detail": r["detail"], "fix": _fix_kind(r["rule"], policy),
                     "protected": False, "tier": tier_of(r["rule"])})
    for r in availability_rows(para_texts, para_is_ref):
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": r["location"], "evidence": r["evidence"],
                     "detail": r["detail"], "fix": _fix_kind(r["rule"], policy),
                     "protected": False, "tier": tier_of(r["rule"])})
    # The live Zotero field state (FMT-Z1..Z4): a document whose citation
    # markers/bibliography disagree with its own citation order is rewritten by
    # the next Word/Zotero refresh, so it must never be treated as clean. Every
    # row is a field-held fact, hence `protected` (the fixer never edits a
    # field result) and `fix=manual` (only Zotero can re-render it). FMT-Z5
    # (the conflicting style stores) is added by `analyse_package`, which has
    # the other package parts.
    for r in zotero_parity_rows(xml, para_texts):
        if r["rule"] == "FMT-Z5":
            continue
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": r["location"], "evidence": r["evidence"],
                     "detail": r["detail"], "fix": "manual",
                     "protected": True, "tier": tier_of(r["rule"])})
    # Display-item ORDER (FMT-O1) is a MANUSCRIPT-BODY convention: a
    # supplementary file references the main figures and arranges its own
    # (the first call-out test would compare mentions of another document's
    # items), and a cover letter has no numbered display items of its own.
    if display_rules_apply(doc):
        for r in display_order_rows(para_texts, para_is_ref, para_is_caption,
                                    para_is_head,
                                    order_policy=str(policy.get("numbering") or "") == "citation"):
            rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                         "location": r["location"], "evidence": r["evidence"],
                         "detail": r["detail"], "fix": _fix_kind(r["rule"], policy),
                         "protected": False, "tier": tier_of(r["rule"])})
    # The FMT-T8d/T8e prose must use the SAME reference definition as the
    # fixer: a template-restyled package leaves the list without the literal
    # `Bibliography` style, and the numbered-entry fallback above is what step 9
    # uses to skip those titles. With the raw style list, the scanner demanded a
    # spelling/hyphenation edit the fixer correctly refused, and `fix` rejected
    # its own output.
    for r in text_style_rows(para_texts, para_is_ref_rows, para_is_head,
                             in_container=para_in_container,
                             in_area=para_in_area,
                             field_spans=field_result_text,
                             # The venue's declared style limits: absent ->
                             # an advisory policy gap, never an invented bar.
                             policy=policy):
        fix = _fix_kind(r["rule"], policy)
        if r.get("protected") and fix == "mechanical":
            fix = "style-field"
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": "document", "evidence": r["evidence"],
                     "detail": r["detail"], "fix": fix,
                     "protected": bool(r.get("protected")),
                     "tier": r.get("tier") or tier_of(r["rule"])})
    emphasis_rows, _emphasis_fixes = emphasis_consistency(styles, paras)
    for r in emphasis_rows:
        rows.append({"rule": r["rule"], "severity": r["severity"], "document": doc,
                     "location": "document", "evidence": r["evidence"],
                     "detail": r["detail"], "fix": _fix_kind(r["rule"], policy),
                     "protected": False})

    # ---- layout consistency and the front-page budget (FMT-T8f/T8g) ----------
    rows.extend(layout_consistency_rows(xml, paras, title_block_end, doc))
    # FMT-T8g is the venue's own front-page rule (AGENTS rule 3): a policy that
    # records no page_budget states none, so the scan files no row for it.
    if ((policy or {}).get("page_budget") or {}).get("front_page_keywords"):
        _fm_row = front_matter_page_break_row(xml, paras, doc)
        if _fm_row:
            rows.append(_fm_row)

    # ---- the venue's DISPLAY rules (FMT-TB1..3 tables, FMT-FG1..3 figures) ---
    # The venue's rules come from `policy["tables"]`/`policy["figures"]` (the
    # profile's own blocks): a kind with no block contributes no rows, and one
    # with a block names the exact item so the review and the producing arms do
    # not have to guess. Neither runs on a supplementary/cover/response document
    # (`display_rules_apply`): the rule is about the manuscript body.
    table_rows, table_inventory = table_conformance_rows(xml, policy, doc)
    figure_rows, figure_inventory = figure_conformance_rows(xml, policy, doc)
    rows.extend(table_rows)
    rows.extend(figure_rows)

    # ---- layout integrity and rendered-bibliography emphasis -----------------
    # These are independent of the venue's display rules: a malformed table grid
    # or a bold year in a reference is wrong under any venue.
    rows.extend(table_layout_rows(xml, styles, doc, policy))
    rows.extend(reference_bold_rows(xml, styles, doc))
    rows.extend(availability_claim_rows(para_texts, doc))

    _fill_missing_row_tiers(rows)
    return {"rows": rows, "paras": len(paras), "words": words, "legend_idx": legend_idx,
            "fields": [f[2][:60] for f in franges],
            "style_survey": style_survey(xml, styles),
            "treatments": {k: sorted(v) for k, v in treatments.items()},
            "title_block_end": title_block_end,
            "tables": table_inventory,
            "figures": figure_inventory}


# Untrusted DOCX input budget: the fixer/repair paths read EVERY part, so a
# small compressed zip bomb could allocate gigabytes. The pipeline's other
# untrusted readers (JSON, e-mail, facts) already cap their input; DOCX did not.
MAX_DOCX_PART_BYTES = 64 * 1024 * 1024
MAX_DOCX_TOTAL_BYTES = 256 * 1024 * 1024


def _docx_zip_problem(pkg: zipfile.ZipFile) -> str:
    """A one-line reason a DOCX archive is over the read budget ("" = ok)."""
    total = 0
    for info in pkg.infolist():
        if info.file_size > MAX_DOCX_PART_BYTES:
            return (f"part {info.filename!r} expands to {info.file_size} bytes "
                    f"(limit {MAX_DOCX_PART_BYTES})")
        total += int(info.file_size or 0)
    if total > MAX_DOCX_TOTAL_BYTES:
        return (f"the archive expands to {total} bytes "
                f"(limit {MAX_DOCX_TOTAL_BYTES})")
    return ""


def _docx_entity_problem(data: bytes, name: str) -> str:
    """A one-line reason an XML part carries a DTD/entity declaration."""
    text = xml_guard_text(data)
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        return f"part {name!r} carries an XML DTD/entity declaration"
    return ""


def _docx_part_bytes(pkg: zipfile.ZipFile, name: str) -> bytes:
    """One package part, read through a bounded descriptor.

    `ZipInfo.file_size` is attacker-controlled central-directory metadata: a
    forged small size passes `_docx_zip_problem`, and `ZipFile.read(name)`
    still inflates the WHOLE member before its CRC check. Read at most one byte
    over the budget and refuse the extra byte, exactly like the pipeline
    reader in `paper_pipeline_parts/p18_helpers.py` (F017/F10).
    """
    try:
        info = pkg.getinfo(name)
    except KeyError as e:
        raise OSError(f"part {name!r} is missing from the package") from e
    if info.file_size > MAX_DOCX_PART_BYTES:
        raise OSError(f"part {name!r} expands to {info.file_size} bytes "
                      f"(limit {MAX_DOCX_PART_BYTES})")
    with pkg.open(info) as fh:
        data = fh.read(MAX_DOCX_PART_BYTES + 1)
    if len(data) > MAX_DOCX_PART_BYTES:
        raise OSError(f"part {name!r} expands to more than {MAX_DOCX_PART_BYTES} bytes")
    return data


def _docx_xml_part_guarded(pkg: zipfile.ZipFile, name: str) -> bytes:
    """One XML part inside the per-part budget, without a DTD/entity.

    The shared reader for every call site that used to hand `z.read(name)` to
    an XML parser: the fixer's own scanner/validator and the template path read
    the same untrusted package as the pipeline, so they must apply the same cap
    and entity refusal (the 2026-10-28 audit's F05).
    """
    data = _docx_part_bytes(pkg, name)
    problem = _docx_entity_problem(data, name)
    if problem:
        raise OSError(problem)
    return data


# PDF-helper output budget: `subprocess.run(..., capture_output=True)` allocates
# every byte the child prints, and a compressed PDF can expand to gigabytes of
# text. The runner below puts stdout/stderr in temporary FILES and refuses a
# stream over this cap (the pipeline's `run_bounded` does the same for its
# children; the formatter cannot import it, so it carries its own copy).
MAX_TOOL_OUTPUT_BYTES = 16 * 1024 * 1024


class ToolOutputOverBudget(OSError):
    """A child process printed more than MAX_TOOL_OUTPUT_BYTES on one stream."""


def _tool_popen_kwargs() -> dict:
    """Put the tool in its OWN process group so a timeout can kill helpers."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_tool_group(proc) -> None:
    """Kill the tool's whole process group, not only its direct child."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (AttributeError, OSError):
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_text_tool(argv, timeout: int, cwd=None, data: bytes = None) -> tuple:
    """Run a child with output bounded in size AND lifetime.

    The old version pointed stdout/stderr at unbounded TemporaryFiles and
    checked their size only after the child exited, so a flooding tool filled
    the disk for the whole timeout; and it killed only the direct child, so a
    pdftotext/convert grandchild survived the timeout (F58/F73). Both streams
    are now drained through capped reader threads, the process GROUP is killed
    the moment the cap is crossed or the timeout expires, and an over-budget
    stream raises `ToolOutputOverBudget` as before.
    """
    cap = MAX_TOOL_OUTPUT_BYTES
    proc = subprocess.Popen([str(a) for a in argv], cwd=cwd,
                            stdin=(subprocess.PIPE if data is not None
                                   else subprocess.DEVNULL),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            **_tool_popen_kwargs())
    over_budget = threading.Event()
    buffers = {}

    def _pump(pipe, key):
        chunks, total = [], 0
        try:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    break
                before = total
                total += len(chunk)
                if total <= cap:
                    chunks.append(chunk)
                else:
                    keep = cap + 1 - before
                    if keep > 0:
                        chunks.append(chunk[:keep])
                    over_budget.set()
                    _kill_tool_group(proc)
        except (OSError, ValueError):
            pass
        finally:
            # Do NOT close the pipe here. `BufferedReader.close()` waits for the
            # lock held by a reader blocked in `read()`; a grandchild that keeps
            # the write end open after the child exits made this finally block
            # forever.
            buffers[key] = b"".join(chunks)

    readers = [threading.Thread(target=_pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, "err"), daemon=True)]
    for thread in readers:
        thread.start()
    # Feed stdin from a DAEMON thread: a child that never reads more than the
    # pipe buffer made a direct `write()` block past the timeout (F39), so the
    # timeout could never fire.
    if data is not None:
        def _feed() -> None:
            try:
                proc.stdin.write(data)
                proc.stdin.close()
            except (OSError, ValueError):
                pass

        threading.Thread(target=_feed, daemon=True).start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tool_group(proc)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
    for thread in readers:
        thread.join(timeout=10)
    for thread, pipe in zip(readers, (proc.stdout, proc.stderr)):
        thread.join(timeout=2)
        if not thread.is_alive():
            # Only a pipe whose reader has finished may be closed; closing a
            # pipe with a live reader deadlocks on the reader's lock.
            try:
                pipe.close()
            except OSError:
                pass
    out = buffers.get("out", b"")
    err = buffers.get("err", b"")
    if over_budget.is_set() or len(out) > cap or len(err) > cap:
        raise ToolOutputOverBudget(
            f"tool output over {cap} bytes "
            f"(stdout={len(out)}, stderr={len(err)})")
    if timed_out:
        raise subprocess.TimeoutExpired(str(argv[0]), timeout)
    return (proc.returncode, out.decode("utf-8", "replace"),
            err.decode("utf-8", "replace"))


def analyse_package(path: Path, policy: dict) -> dict:
    app_pages = None
    sizes, doc_rels, aux_parts, aux_xml, part_targets = {}, {}, [], {}, {}
    # A FIFO named `trap.docx` wedged the scanner forever inside ZipFile(); a
    # named path is only a package when it is a regular file (the corpus walker
    # already refuses symlinks).
    problem = _input_file_problem(path)
    if problem:
        row = {"rule": "FMT-X1", "severity": "high", "document": Path(path).name,
               "location": "-", "evidence": problem,
               "detail": "unreadable DOCX package",
               "fix": "manual", "protected": False, "tier": "finding"}
        return {"file": str(path), "rows": [row], "by_rule": {"FMT-X1": 1},
                "high": 1, "medium": 0, "low": 0, "documents": {}}
    try:
        with zipfile.ZipFile(path) as pkg:
            problem = _docx_zip_problem(pkg)
            if problem:
                raise ValueError(problem)
            # A repeated member name is an ambiguous package: the fixer refuses
            # it as unreadable, so the scanner must not report it clean.
            problem = _docx_duplicate_member_problem(pkg)
            if problem:
                raise ValueError(problem)
            raw = _docx_part_bytes(pkg, "word/document.xml")
            problem = _docx_entity_problem(raw, "word/document.xml")
            if problem:
                raise ValueError(problem)
            styles = parse_styles(pkg)
            xml = ooxml_part_text(raw)
            # The body must PARSE, not merely decode: the regex rules below
            # tolerate malformed XML, so without this fence `scan` reported a
            # broken document "clean" while `validate`/`fix` rejected it. The
            # FMT-X1 handler below already covers ParseError.
            ET.fromstring(xml)
            # Embedded-image geometry: the image parts' own pixels, resolved
            # through each part's relationship file (document + header/footer,
            # where the logo lives).
            sizes = media_pixel_sizes(pkg)
            doc_rels = part_rels(pkg, "word/document.xml")
            # Header/footer parts can carry a VENUE name (`footer_venue_default.xml`)
            # as well as a numbered one; the old `\d*` regex read only the numbered
            # parts, so the part actually printed was never scanned and an orphan
            # numbered part produced the row instead.
            rels_name = "word/_rels/document.xml.rels"
            if rels_name in pkg.namelist():
                rels_xml = ooxml_part_text(_docx_part_bytes(pkg, rels_name))
                for rel in _rels_entries(rels_xml):
                    if rel["type"] in ("header", "footer"):
                        target = str(rel["target"]).lstrip("/").replace("\\", "/")
                        part_targets[rel["id"]] = (target if target.startswith("word/")
                                                   else "word/" + target)
            for name in sorted(pkg.namelist()):
                if re.match(r"word/(?:header|footer)[A-Za-z0-9_\-]*\.xml$", name):
                    aux_parts.append((name, part_rels(pkg, name)))
                    aux_xml[name] = ooxml_part_text(_docx_part_bytes(pkg, name))
            if "docProps/app.xml" in pkg.namelist():
                m = re.search(r"<Pages>(\d+)</Pages>",
                              ooxml_part_text(_docx_part_bytes(pkg, "docProps/app.xml")))
                if m:
                    app_pages = int(m.group(1))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, UnicodeDecodeError, OSError,
            RuntimeError, NotImplementedError, ValueError, zlib.error, EOFError) as e:
        # zlib.error (a corrupt DEFLATE member) and EOFError (a truncated
        # stream) are not OSError subclasses: they escaped the FMT-X1 refusal
        # and produced a traceback instead of an unreadable-package row (F25).
        # RuntimeError is what `zipfile` raises for an ENCRYPTED entry (and
        # NotImplementedError for an unsupported compression method): a
        # password-protected .docx is unreadable like any other, not a crash.
        row = {"rule": "FMT-X1", "severity": "high", "document": path.name, "location": "-",
               "evidence": f"{type(e).__name__}: {e}", "detail": "unreadable DOCX package",
               "fix": "manual", "protected": False, "tier": "finding"}
        return {"file": str(path), "rows": [row], "by_rule": {"FMT-X1": 1},
                "high": 1, "medium": 0, "low": 0, "documents": {}}
    res = analyse_document(xml, styles, policy, path.name, sizes=sizes, rels=doc_rels)
    # F167/F168: a venue-template derivation failure is a NAMED coverage gap,
    # never a silent "the rule does not apply".
    for _gap in (policy or {}).get("venue_derivation_gaps") or []:
        res["rows"].append({
            "rule": "FMT-X3", "severity": "low", "document": path.name,
            "location": "venue template", "evidence": str(_gap),
            "detail": ("a venue-template check could not be derived; this is a "
                       "coverage gap, not a clean result"),
            "fix": "manual", "protected": False, "tier": "advisory", "gap": True})
    # FMT-Z5: the document's Zotero citation STYLE is recorded in more than one
    # place (`word/settings.xml` docVars and, in newer versions, the
    # `docProps/custom.xml` property). They can disagree after an upgrade or a
    # partial re-save, and the next refresh then re-renders every bibliography
    # entry in the other CSL style -- a whole-package formatting change with no
    # other warning. Only this package-level pass can see both stores.
    try:
        with zipfile.ZipFile(path) as pkg:
            zotero_parts = {}
            for cand in ("word/settings.xml", "docProps/custom.xml"):
                if cand in pkg.namelist():
                    zotero_parts[cand] = ooxml_part_text(_docx_part_bytes(pkg, cand))
            for cand in pkg.namelist():
                if re.match(r"customXml/item\d*\.xml$", cand):
                    zotero_parts[cand] = ooxml_part_text(_docx_part_bytes(pkg, cand))
            styles_found = zotero_style_ids(zotero_parts)
            if len(set(styles_found.values())) > 1:
                res["rows"].append({
                    "rule": "FMT-Z5", "severity": "medium", "document": path.name,
                    "location": "document preferences",
                    "evidence": "; ".join(f"{p} -> {s}" for p, s in sorted(styles_found.items())),
                    "detail": "the document carries more than one Zotero citation-style "
                              "identifier; a Word/Zotero refresh re-renders every "
                              "bibliography entry in whichever store it honours, so the "
                              "reference FORMAT can change (and no longer match the target "
                              "journal's style) without any other warning",
                    "fix": "manual", "protected": True, "tier": tier_of("FMT-Z5")})
    except (zipfile.BadZipFile, KeyError, OSError, RuntimeError,
            NotImplementedError, UnicodeDecodeError, ValueError,
            ET.ParseError, zlib.error, EOFError) as exc:
        # The SAME unreadable-package tuple the document-read block above
        # catches: `pkg.read` raises RuntimeError for an ENCRYPTED entry and
        # NotImplementedError for an unsupported compression method, so the
        # narrow tuple let a bad word/settings.xml escape analyse_package and
        # abort the whole corpus scan instead of yielding a reported package.
        # The style-store class is a named gap here, not a silent pass.
        res["rows"].append({
            "rule": "FMT-Z5", "severity": "low", "document": path.name,
            "location": "document preferences",
            "evidence": f"the Zotero style store(s) could not be read: "
                        f"{type(exc).__name__}: {exc}",
            "detail": ("the package-level style-store check (FMT-Z5) is a named gap "
                       "for this file: word/settings.xml, docProps/custom.xml or a "
                       "customXml payload could not be read, so two conflicting "
                       "stores could not be ruled out"),
            "fix": "manual", "protected": False, "tier": "advisory"})
    # Only a REFERENCED header/footer part is printed: the template packages
    # carry orphan numbered parts (footer2.xml) that Word never uses, and a row
    # against one of those is a false positive.
    # `attr_of` accepts single- or double-quoted attributes; OOXML permits both.
    prefixes = _rel_prefixes(xml) or {"r"}
    ref_ids = {_attached_template_rid(m.group(0), prefixes)
               for m in re.finditer(r"<w:(?:header|footer)Reference\b[^>]*>",
                                    _mask_noncontent(xml))}
    ref_ids.discard(None)
    referenced = {part_targets[rid] for rid in ref_ids if rid in part_targets}
    res["rows"].extend(page_field_rows(
        [(name, aux_xml[name]) for name in sorted(referenced) if name in aux_xml],
        path.name))
    for name, rels in aux_parts:
        if name not in referenced:
            # The SAME rule as FMT-S10 above: an orphan part is not printed, and
            # the fixer now neither repairs nor verifies it. Scanning its image
            # geometry would file a mechanical FMT-IM1 row that `fix` reports as
            # resolved but never repairs (scan: 2 rows, fix: ok, scan again: 1).
            continue
        aux_rows, _aux_fixes = drawing_geometry_rows(
            aux_xml.get(name, ""), rels, sizes, path.name, policy,
            location_prefix=f"{posixpath.basename(name)} p")
        res["rows"].extend(aux_rows)
    # F029: tracked changes and proofing marks in a referenced header/footer
    # (and in footnotes/endnotes/comments) are revision marks too: scanning only
    # word/document.xml printed FMT-S4 clean for a package whose only w:ins/w:del
    # lived in an auxiliary part.
    _aux_rev_parts = [(n, aux_xml.get(n, "")) for n in sorted(referenced)
                      if n in aux_xml]
    with contextlib.suppress(zipfile.BadZipFile, KeyError, OSError,
                             RuntimeError, NotImplementedError, zlib.error, EOFError):
        with zipfile.ZipFile(path) as _pkg:
            for _n in ("word/footnotes.xml", "word/endnotes.xml",
                       "word/comments.xml"):
                if _n in _pkg.namelist():
                    _aux_rev_parts.append(
                        (_n, ooxml_part_text(_docx_part_bytes(_pkg, _n))))
    for name, ax in _aux_rev_parts:
        # Same live-content reading as the document counter above.
        ax_scan = _revision_scan_text(ax)
        _n_ins = len(re.findall(r"<w:ins(?=[\s/>])", ax_scan))
        _n_del = len(re.findall(r"<w:del(?=[\s/>])", ax_scan))
        _n_other = len(OTHER_REVISION_MARK_RE.findall(ax_scan))
        if _n_ins or _n_del or _n_other:
            _other = f" / {_n_other} other revision mark(s)" if _n_other else ""
            res["rows"].append({
                "rule": "FMT-S4", "severity": "high", "document": path.name,
                "location": posixpath.basename(name),
                "evidence": (f"tracked changes present in {name}: {_n_ins} ins / "
                             f"{_n_del} del{_other}"),
                "detail": ("a final package must not carry revision marks; accept "
                           "or reject them first"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-S4")})
        _n_proof = len(PROOFERR_RE.findall(ax_scan))
        if _n_proof:
            res["rows"].append({
                "rule": "FMT-S5", "severity": "low", "document": path.name,
                "location": posixpath.basename(name),
                "evidence": f"{_n_proof} proofing marker(s) (w:proofErr)",
                "detail": ("the part was last saved with unaccepted spelling/grammar "
                           "marks"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-S5")})
    # The cover letter's two-page budget: a rendered PDF beside the .docx is
    # authoritative; without one, the cached Pages value is reported (and the
    # row says which source it came from -- the cache can be stale).
    _cv = (policy or {}).get("cover_letter")
    _cv_names = (_cv.get("manuscript_article_type_names") or ()
                 if isinstance(_cv, dict) else ())
    if is_cover_letter_doc(path.name, _cv_names):
        # ONE name predicate with FMT-CL1 (including the run's own article-type
        # spellings): the old local `cover...letter` substring missed a letter
        # named `Letter.docx`/`plainLetter.docx` and false-matched
        # `recover_letter.docx`.
        pages, src = None, ""
        pdf = path.with_suffix(".pdf")
        if pdf.is_file() and shutil.which("pdftotext"):
            try:
                # Bounded FILE-backed output: a compressed PDF can expand to
                # gigabytes of text, and capture_output allocated all of it.
                _rc, txt, _err = _run_text_tool(
                    ["pdftotext", "-layout", str(pdf), "-"], 60)
                if _rc == 0 and txt.strip():
                    pages, src = (blank_pages_in_text(txt)["pages"],
                                  "the rendered PDF beside it")
                else:
                    # A non-zero exit (or an empty extraction) is an UNREADABLE
                    # pdf: `check_pdf` treats the same status as "the PDF could
                    # not be read". Assigning 0 pages here made `pages` non-None,
                    # so the cached-value fallback and the budget row never ran
                    # and a corrupt render silently skipped FMT-T8h.
                    print(f"warning: pdftotext could not read {pdf.name} "
                          f"(exit {_rc}); using the cached page count", file=sys.stderr)
            except (OSError, subprocess.SubprocessError) as e:
                # A wedged or erroring pdftotext must degrade to the cached value,
                # never abort the whole corpus scan (the sibling helpers catch
                # exactly this tuple). `pages` stays None so the fallback runs.
                print(f"warning: pdftotext failed on {pdf.name} ({type(e).__name__}); "
                      f"using the cached page count", file=sys.stderr)
        if pages is None and app_pages is not None:
            pages, src = app_pages, "the cached docProps/app.xml value -- render to confirm"
        _pb = (policy or {}).get("page_budget") or {}
        _max = _pb.get("cover_letter_max_pages") if isinstance(_pb, dict) else None
        if pages and isinstance(_max, int) and pages > _max:
            res["rows"].append(cover_letter_page_row(path, pages, src, _max))
        elif pages is None and _max is not None:
            # Neither the rendered PDF nor the cached page count could state the
            # length: record the unexamined class rather than let the budget look
            # enforced (a skipped check is reported as skipped).
            res["rows"].append({
                "rule": "FMT-T8h", "severity": "low", "document": path.name,
                "location": "document",
                "evidence": "the cover letter's page count could not be read",
                "detail": ("the cover-letter page budget was NOT checked: the rendered "
                           "PDF could not be parsed and the DOCX carries no cached page "
                           "count; render the letter or open it and confirm the budget"),
                "fix": "manual", "protected": False})
    # The cover letter formatted in the MANUSCRIPT template (FMT-CL1): the venue
    # policy carries the manuscript template's own front-matter style ids and
    # header/footer part hashes, so a stamped letter is a deterministic row --
    # never only an agent's visual impression.
    res["rows"].extend(cover_letter_stamp_rows(path, policy))
    # FMT-IM6: the placed raster's own type size (FMT-IM4 only checks dpi;
    # a 300-dpi image drawn at half width still halves the printed type).
    # `figure_ocr=false` turns off OCR; FMT-IM6 cannot be measured without it,
    # so it becomes a recorded gap instead of an unconditional tesseract call.
    if _policy_flag(policy, "figure_ocr", True):
        res["rows"].extend(figure_text_size_rows(path, policy))
    elif sizes and float(policy.get("min_figure_text_pt")
                         or (policy.get("figure_text") or {}).get("min_pt") or 0) > 0:
        res["rows"].append({
            "rule": "FMT-IM6", "severity": "low", "document": path.name,
            "location": "figures", "evidence": "figure_ocr is off",
            "detail": ("the embedded figure-text-size class (FMT-IM6) was NOT examined: "
                       "measure the artwork's type at the printed width or re-run with "
                       "figure_ocr on"),
            "fix": "manual", "protected": False, "tier": "advisory"})
    _fill_missing_row_tiers(res["rows"])
    counts = Counter(r["rule"] for r in res["rows"])
    return {"file": str(path), "rows": res["rows"], "by_rule": dict(counts),
            "high": sum(1 for r in res["rows"] if r["severity"] == "high"),
            "medium": sum(1 for r in res["rows"] if r["severity"] == "medium"),
            "low": sum(1 for r in res["rows"] if r["severity"] == "low"),
            "documents": {path.name: res}}


def docx_files_under(dirp: Path) -> list:
    """Every .docx under a directory, EITHER extension case.

    `rglob("*.docx")` is case-SENSITIVE on Linux, so a Word-authored
    `REPORT.DOCX` was invisible to the scan and validate paths (the corpus
    itself copies any file, so the document was in the package but never
    checked). The set dedupes on case-insensitive filesystems.
    """
    # Match the suffix case-insensitively on every entry: rglob("*.docx") and
    # rglob("*.DOCX") both miss `Main.Docx` on a case-sensitive filesystem.
    # A FILE symlink is not package content (the corpus walker refuses one):
    # following it made the formatter read and report on a document outside the
    # package, whose target may be a private local file. A FIFO/socket/device
    # named `*.docx` must not be handed to ZipFile() (it blocks forever); the
    # `is_file() or is_dir()` test admits regular files AND a directory named
    # `x.docx`, which analyse_package reports as FMT-X1 instead of opening it.
    return sorted({p for p in dirp.rglob("*")
                   if p.suffix.lower() == ".docx"
                   and (p.is_file() or p.is_dir()) and not p.is_symlink()})


def scan_paths(paths: list, policy: dict) -> dict:
    """Scan the corpus documents under `paths`.

    Difference-tracking auxiliaries (`*.tracking-<token>.<ext>` and their
    `*.logging-<token>.<ext>` fallbacks -- see `_is_aux_name()`) and the stage
    scratch under any `work/` directory are NOT corpus content (the pipeline
    strips both from every judged/pinned corpus), so they are skipped: scanning
    them inflated one real sandbox report to 971 findings and hid the signal.
    There is deliberately no switch back: they are never corpus content.

    The scratch/evidence test is made on the path RELATIVE to the scanned root:
    a package that merely lives below an ancestor named `work/` or `raw-data/`
    (for example the run's own `--root` tree) is still the package to scan.
    """
    docs = []
    for p in paths:
        if not p.exists():
            continue
        files = (docx_files_under(p) if p.is_dir()
                 else ([p] if not p.is_symlink() and p.is_file() else []))
        for f in files:
            if f.name.startswith("~$") or _is_aux_name(f.name):
                continue
            rel_parts = (f.relative_to(p).parts[:-1]
                         if p.is_dir() and f.is_relative_to(p) else ())
            if any(part == "work" for part in rel_parts):
                continue
            if any(is_evidence_part(part) for part in rel_parts):
                # The EVIDENCE areas are not submission content: a reviewer's
                # .docx report or a data-source document is never a submission
                # formatting finding.
                continue
            docs.append(analyse_package(f, policy))
    rows = [r for d in docs for r in d["rows"]]
    if _policy_flag(policy, "figure_ocr", True):
        texts = []
        for d in docs:
            try:
                with zipfile.ZipFile(d["file"]) as z:
                    # analyse_package's FMT-X1 row is a REPORT, not a skip: the
                    # OCR loop used to re-read the same over-budget/entity
                    # package with no guard, undoing the fence. Apply the same
                    # archive budget and per-part DTD/entity check here.
                    if _docx_zip_problem(z):
                        continue
                    dxml = ooxml_part_text(_docx_xml_part_guarded(
                        z, "word/document.xml"))
                texts.append("\n".join(text_of(pp[2]) for pp in paragraphs(dxml)))
            except (OSError, zipfile.BadZipFile, KeyError, RuntimeError,
                    NotImplementedError):
                continue
        images = []
        for p in paths:
            if not p.is_dir():
                continue
            for q in sorted(p.rglob("*")):
                if not q.is_file() or q.is_symlink() \
                        or q.suffix.lower() not in (".png", ".jpg", ".jpeg",
                                                    ".tif", ".tiff"):
                    # A symlinked image's target is outside the package (and
                    # may be sent to OCR); the corpus walker refuses one too.
                    continue
                if any(part == "work" or is_evidence_part(part)
                       for part in (q.relative_to(p).parts[:-1]
                                    if p.is_dir() and q.is_relative_to(p) else ())):
                    continue
                images.append(q)
        if images:
            rows.extend(figure_label_rows(images, vocabulary_terms(texts)))
    return {"files": [d["file"] for d in docs], "documents": docs, "rows": rows,
            "by_rule": dict(Counter(r["rule"] for r in rows)),
            "high": sum(1 for r in rows if r["severity"] == "high"),
            "medium": sum(1 for r in rows if r["severity"] == "medium"),
            "low": sum(1 for r in rows if r["severity"] == "low")}


def format_note(info) -> str:
    """One-line summary for the pipeline's setup/decide output."""
    if not info:
        return "not verified (no formatting scan recorded)"
    rows = info.get("rows") or []
    if not rows:
        return "OOXML formatting: clean (no structural/typographic findings)"
    _rules = sorted((info.get("by_rule") or {}).items(),
                    key=lambda kv: (-int(kv[1]), str(kv[0])))
    top = ", ".join(f"{k} x{v}" for k, v in _rules[:5])
    if len(_rules) > 5:
        _more = sum(int(v) for _k, v in _rules[5:])
        top += (f", … (+{len(_rules) - 5} more rule code(s), "
                f"{_more} more finding(s))")
    # A caller that passes only {"rows": ...} (the figure scan) has no severity
    # counters: derive them from the rows instead of printing zeros.
    def _count(level):
        if level in info:
            return info[level]
        return sum(1 for r in rows if str(r.get("severity") or "") == level)
    return (f"OOXML formatting: {len(rows)} finding(s) [{_count('high')} high, "
            f"{_count('medium')} medium, {_count('low')} low]: {top}")


# --------------------------------------------------------------------------
# fixing (byte-level splices, applied back-to-front, self-verified)
# --------------------------------------------------------------------------

def apply_edits(xml: str, edits: list) -> str:
    # Back-to-front splicing is correct only for NON-OVERLAPPING ranges. An
    # overlapping/contained range used to be applied against coordinates the
    # earlier splice had already shifted, silently deleting the bytes between
    # the two edits (field unlink, fix_document and bibliography repair all use
    # this shared writer). Keep the first-started range of each group -- of two
    # sharing a start the WIDER one, so a containing range owns its contents --
    # and drop the ranges it subsumes or partially overlaps, exactly as
    # `rewrite_text_spans` resolves its overlapping edits.
    accepted, insertions = [], []
    for start, end, new in sorted(edits, key=lambda e: (e[0], -e[1])):
        if start == end:
            # A ZERO-LENGTH insertion is not an overlapping range: sorting
            # `(5,10)` before `(5,5)` made the insertion look contained and
            # silently dropped it although `rewrite_text_spans` keeps both
            # (F056).
            insertions.append((start, end, new))
            continue
        if accepted and start < accepted[-1][1]:
            continue
        accepted.append((start, end, new))
    # An insertion STRICTLY inside an accepted replacement is ambiguous (the
    # replaced bytes are gone); one anchored at either boundary is well defined
    # and is kept.
    insertions = [ins for ins in insertions
                  if not any(a < ins[0] < b for a, b, _n in accepted)]
    events = ([(a, 1, b, n) for a, b, n in accepted]
              + [(a, 0, b, n) for a, b, n in insertions])
    events.sort(key=lambda e: (e[0], e[1], -e[2]))
    out, cursor = [], 0
    for start, _prio, end, new in events:
        if start < cursor:
            continue
        out.append(xml[cursor:start])
        out.append(new)
        cursor = end
    out.append(xml[cursor:])
    return "".join(out)


# CT_PPrBase's children that PRECEDE `w:spacing`, in schema order: a child spliced
# into a `w:pPr` must land after every one of them or the emitter produces a
# schema-invalid property bag that only a real OOXML validator notices.
PPR_SPACING_AFTER = ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr",
                     "widowControl", "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs",
                     "suppressAutoHyphens", "kinsoku", "wordWrap", "overflowPunct",
                     "topLinePunct", "autoSpaceDE", "autoSpaceDN", "bidi", "adjustRightInd",
                     "snapToGrid")


def insert_into_ppr(para: str, element: str, after=("pStyle", "keepNext", "keepLines")) -> str:
    # A host can lack a pPr even when its text box has one.
    opening = _PARAGRAPH_PROPERTIES_RE.match(para)
    ppr = ppr_of(para[opening.end():]) if opening else None
    if ppr is None:
        paragraph_tag = _PARAGRAPH_OPEN_RE.match(para)
        tag_end = paragraph_tag.end() if paragraph_tag else para.find(">") + 1
        head, tail = para[:tag_end], para[tag_end:]
        if head.rstrip().endswith("/>"):
            # A self-closing paragraph (`<w:p w:rsidR="..."/>`, what python-docx
            # emits for an empty paragraph) has no `>` that closes an open tag:
            # inserting after it would orphan the properties OUTSIDE the
            # paragraph and produce schema-invalid XML. Expand the tag first.
            head = head.rstrip()[:-2].rstrip() + ">"
            tail = "</w:p>" + tail
        return head + "<w:pPr>" + element + "</w:pPr>" + tail
    pos = 0
    for tag in after:
        # Only a DIRECT child may anchor the insert: a pStyle inside
        # w:pPrChange is revision history, not live formatting.
        span = _child_element_span(ppr, tag)
        if span:
            pos = max(pos, span[1])
    if pos == 0:
        # Anchor at the END of the `w:pPr` open tag, not at a fixed offset: Word
        # writes attributes on it (`<w:pPr w:rsidR="...">`), and splicing a child
        # in after a fixed `len("<w:pPr>")` corrupts the tag. A self-closing
        # `w:pPr` has to be expanded before the child can go inside it.
        m = _PARAGRAPH_PROPERTIES_OPEN_RE.match(ppr)
        if m and m.group(0).rstrip().endswith("/>"):
            head = m.group(0).rstrip()[:-2].rstrip() + ">"
            at = opening.end()
            return para[:at] + head + element + "</w:pPr>" + para[at + len(ppr):]
        pos = m.end() if m else len("<w:pPr>")
    at = opening.end() + pos
    return para[:at] + element + para[at:]


def _unlink_fields(xml: str) -> tuple:
    """Flatten ONLY Zotero fields; keep their RESULT runs as plain text.

    A PAGE/SEQ/REF/TOC field is not a Zotero citation: the old walk removed
    every fldChar begin/end and every instrText in any field, so
    `--unlink-zotero-fields` also destroyed page numbers and cross-references.
    `zotero_field_report()` already identifies the Zotero item/bibliography
    fields (complex fldChar and `w:fldSimple` alike), so flatten exactly those
    spans and leave every other field byte-identical.
    """
    report = zotero_field_report(xml)
    edits, removed = [], 0
    for f in report.get("fields") or []:
        if f.get("kind") not in ("item", "bibliography"):
            continue                       # PAGE/SEQ/REF/TOC and other live fields stay
        s, e = f.get("begin"), f.get("end")
        if not isinstance(s, int) or not isinstance(e, int) or e <= s:
            continue
        chunk = xml[s:e]
        field_edits = []
        # The field REPORT's offsets point at the fldChar elements INSIDE their
        # runs. Slicing xml[s:e] therefore starts/ends mid-run and RUN_RE cannot
        # match the enclosing begin/end run, so those runs (and a single-run
        # field) survived a reported unlink. Walk the WHOLE run spans that
        # overlap the field instead: drop the fldChar/instrText elements, and
        # remove a run only when nothing but properties is left in it (a result
        # run keeps its text, exactly like the w:fldSimple branch below).
        for m in RUN_RE.finditer(xml):
            r0, r1 = m.start(), m.end()
            if r1 <= s or r0 >= e:
                continue
            run = m.group(0)
            elems = [(r0 + em.start(), r0 + em.end(), "")
                     for em in re.finditer(
                         r"<w:fldChar(?=[\s/>])[^>]*/>|<w:fldChar(?=[\s/>])[^>]*>.*?</w:fldChar>"
                         r"|<w:instrText(?=[\s/>])[^>]*>.*?</w:instrText>"
                         r"|<w:instrText(?=[\s/>])[^>]*/>",
                         run, re.S)]
            if not elems:
                continue
            remain = run
            for a, b, _r in sorted(elems, key=lambda x: -x[0]):
                remain = remain[:a - r0] + remain[b - r0:]
            has_content = re.search(
                r"<w:t(?:\s[^>]*)?>[^<]|<w:(?:drawing|pict|object|br|cr|tab|ptab|"
                r"noBreakHyphen|sym|commentReference|footnoteReference|"
                r"endnoteReference|delText|softHyphen)(?=[\s/>])", remain)
            if has_content:
                field_edits.extend(elems)
            else:
                field_edits.append((r0, r1, ""))
        # `w:fldSimple` carries no fldChar/instrText runs: remove only its
        # tags, so the result runs stay as plain text.
        for m in re.finditer(r"<w:fldSimple\b" + _XML_ATTRIBUTES + r"/>"
                             r"|<w:fldSimple\b" + _XML_ATTRIBUTES + r">"
                             r"|</w:fldSimple\s*>", chunk):
            field_edits.append((s + m.start(), s + m.end(), ""))
        if field_edits:
            edits.extend(field_edits)
            removed += 1
    # A run that carries two adjacent fields was visited once per field; apply
    # each byte range once (a duplicated splice would delete a second span).
    return apply_edits(xml, sorted(set(edits))), removed


def _romanize_continuation_run(run: str) -> str | None:
    """Split a run-on journal emphasis so only the journal titles stay italic.

    `journal_emphasis_runs` reports the WHOLE run as the continuation when the
    title and the ordinary prose that wrongly continues it share one run.
    Turning that whole run roman de-italicized the title too, and the post-scan
    could not report it any more (the now-roman run is no longer `_title_only`).
    Split at every journal-title boundary instead and de-emphasize only the
    prose. `None` means the run cannot be split without dropping a non-text
    child (a field, drawing or break); the caller then leaves the row to the
    report instead of corrupting the run.
    """
    text = text_of(run)
    # The same URL mask the analysis uses: a journal-like word inside a URL is
    # not a title, and masking preserves the character offsets used below.
    probe = URL_RE.sub(lambda m: " " * len(m.group(0)), text)
    spans, pos = [], 0
    for name in journal_matches(probe):
        at = probe.find(name, pos)
        if at < 0:
            return None
        spans.append((at, at + len(name)))
        pos = at + len(name)
    if not spans:
        return _emphasis_run(run, False)
    remaining, base, out = run, 0, []
    for start, end in spans:
        if start > base:
            pieces = split_run_text_span(remaining, 0, start - base)
            if pieces is None:
                return None
            head, middle, remaining = pieces
            if head:
                out.append(head)
            out.append(_emphasis_run(middle, False))
        pieces = split_run_text_span(remaining, 0, end - start)
        if pieces is None:
            return None
        head, middle, remaining = pieces
        if head:
            out.append(head)
        out.append(_emphasis_run(middle, True))
        base = end
    if remaining:
        out.append(_emphasis_run(remaining, False))
    return "".join(out)


def _caption_weight_key(para: str) -> tuple | None:
    """(kind, normalized label) for a caption paragraph, or None."""
    text = text_of(para)
    m = FIGURE_CAPTION_RE.match(text)
    kind = "figure"
    if m is None:
        m = TABLE_CAPTION_RE.match(text)
        kind = "table"
    if m is None:
        return None
    return kind, " ".join(m.group(0).split()).lower()


def _map_caption_weight_mask(base_text: str, base_mask: list,
                             cand_text: str) -> list:
    """Carry the BASE per-character bold mask onto the CANDIDATE text.

    `SequenceMatcher` aligns the (possibly edited) caption strings. Equal
    spans keep their base weight character-for-character; an inserted or
    replaced span inherits the base weight at the aligned position. That is
    what restores a bold panel label (`a`, `b`, ...) while leaving the written
    body roman after a rewrite has flattened both into one bold run.
    """
    target = [False] * len(cand_text)
    sm = difflib.SequenceMatcher(None, base_text, cand_text, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            target[j1:j2] = base_mask[i1:i2]
        elif tag in ("replace", "insert"):
            span = i2 - i1
            for k in range(j2 - j1):
                if span:
                    idx = i1 + min(span - 1, int(k * span / max(1, j2 - j1)))
                    target[j1 + k] = base_mask[idx] if 0 <= idx < len(base_mask) else False
                else:
                    idx = i1 - 1 if i1 > 0 else i1
                    target[j1 + k] = base_mask[idx] if 0 <= idx < len(base_mask) else False
    return target


def _rewrite_run_bold_segments(run: str, items: list) -> str:
    """`run` with (start, end, bold) segments applied, back to front.

    Uses `split_run_text_span` so a run carrying a non-text child (field,
    drawing, break) is never cloned into three copies; a span that cannot be
    mapped simply stays as it was. Iterative (not recursive): a paragraph with
    hundreds of alternating formatting islands can exceed Python's recursion
    limit when the rewrite flattened it into one run.
    """
    if not items:
        return run
    current = run
    suffix_parts = []
    for start, end, want in reversed(items):
        pieces = split_run_text_span(current, start, end)
        if pieces is None:
            continue
        head, middle, tail = pieces
        suffix_parts.append(tail)
        suffix_parts.append(_bold_run(middle, want))
        current = head
    return current + "".join(reversed(suffix_parts))


def _rewrite_paragraph_bold_mask(para: str, target_mask: list, styles: dict) -> str:
    """`para` with text runs restyled to `target_mask`, field runs untouched."""
    runs_info = runs(para)
    if sum(len(text_of(r[2])) for r in runs_info) != len(text_of(para)):
        return para
    flags = _caption_field_run_flags(para)
    style = _para_style(para)
    pos, edits = 0, []
    for (_r0, _r1, run), in_field in zip(runs_info, flags):
        rtext = text_of(run)
        if not rtext or in_field:
            pos += len(rtext)
            continue
        local = target_mask[pos:pos + len(rtext)]
        current = run_is_bold(styles, style, run)
        pos += len(rtext)
        if all(bool(b) == bool(current) for b in local):
            continue
        items, start = [], 0
        for i in range(1, len(rtext) + 1):
            if i == len(rtext) or bool(local[i]) != bool(local[start]):
                items.append((start, i, bool(local[start])))
                start = i
        new_run = _rewrite_run_bold_segments(run, items)
        if new_run != run:
            edits.append((_r0, _r1, new_run))
    return apply_edits(para, edits) if edits else para


def _run_rpr_signature(run: str) -> str:
    """The run's live direct `w:rPr` content, or "" when it carries none.

    `w:rPrChange` holds the PRE-edit formatting and is not the live properties;
    `live_rpr` removes it. A self-closing/empty rPr counts the same as absent:
    both mean the run inherits its formatting from the style. The inner XML
    (not the `<w:rPr>` wrapper) is the portable unit a base run can donate.
    """
    rpr = live_rpr(rpr_of(run))
    if not rpr or re.fullmatch(r"<w:rPr(?=[\s/>])[^>]*/>", rpr, re.S):
        return ""
    m = re.match(r"<w:rPr(?=[\s/>])[^>]*>", rpr, re.S)
    if not m:
        return rpr
    inner = rpr[m.end():]
    return re.sub(r"</w:rPr\s*>\s*$", "", inner, flags=re.S)


def _paragraph_rpr_mask(para: str) -> list | None:
    """One live direct-rPr signature per character; None for field runs.

    A run-text mismatch is refused rather than guessed at. Complex and simple
    field runs are marked by `_caption_field_run_flags`.
    """
    runs_info = runs(para)
    if sum(len(text_of(r[2])) for r in runs_info) != len(text_of(para)):
        return None
    flags = _caption_field_run_flags(para)
    mask = []
    for (_r0, _r1, run), in_field in zip(runs_info, flags):
        sig = None if in_field else _run_rpr_signature(run)
        mask.extend([sig] * len(text_of(run)))
    return mask


def _paragraph_first_text_signature(para: str) -> str | None:
    """The first non-field text run's direct-rPr signature, or None."""
    flags = _caption_field_run_flags(para)
    for (_r0, _r1, run), in_field in zip(runs(para), flags):
        if not in_field and text_of(run):
            return _run_rpr_signature(run)
    return None


def _run_format_state(styles: dict, para_style: str | None, run: str) -> tuple:
    """Direct/effective character-formatting state of one run.

    This is the visible-state vector the guided-review formatting audit needs:
    bold, italic, underline, strike, caps/small caps, colour, highlight,
    superscript/subscript, character style, direct font and direct size. A
    field run is filtered by the caller, not here. The labels are stable and
    human-readable so a row can say exactly which property is out of place.
    """
    rpr = _mask_noncontent(live_rpr(rpr_of(run)))
    props = []
    if run_is_bold(styles, para_style, run):
        props.append("bold")
    if run_is_italic(styles, para_style, run):
        props.append("italic")
    if is_on(rpr, "u"):
        props.append("underline")
    for tag in ("strike", "dstrike", "caps", "smallCaps"):
        if is_on(rpr, tag):
            props.append(tag)
    vert = elem_val(rpr, "vertAlign")
    if vert and str(vert).lower() not in ("baseline", "none"):
        low = str(vert).lower()
        props.append("sup" if low == "superscript" else
                     "sub" if low == "subscript" else f"vert={vert}")
    color = elem_val(rpr, "color")
    if color and str(color).lower() not in ("auto", "000000", "0"):
        props.append(f"color={color}")
    highlight = elem_val(rpr, "highlight")
    if highlight and str(highlight).lower() not in ("none", ""):
        props.append(f"highlight={highlight}")
    rstyle = elem_val(rpr, "rStyle")
    if rstyle and not re.search(r"hyper|internetlink|zotero|bibliography", str(rstyle), re.I):
        props.append(f"style={rstyle}")
    font = _run_font(run)
    if font:
        props.append(f"font={font}")
    sizes = sorted(set(_run_sizes(run)))
    if sizes:
        props.append("size=" + ",".join(str(x) for x in sizes))
    return tuple(props)


def _format_state_text(state) -> str:
    if state is None:
        return "field/excluded"
    return ", ".join(state) if state else "no direct formatting"


def _state_emphatic(state) -> bool:
    """True when a state carries an emphasis-like property (not just font/size)."""
    if not state:
        return False
    return any(prop in {"bold", "italic", "underline", "strike", "dstrike",
                        "caps", "smallCaps"}
               or prop.startswith(("color=", "highlight=", "sup", "sub", "style="))
               for prop in state)


def _state_has_vert(state) -> bool:
    return bool(state) and any(str(p) in ("sup", "sub") or str(p).startswith("vert=")
                               for p in state)


def _paragraph_format_mask(para: str, styles: dict) -> list | None:
    """One visible-format state per character; None for fields/unknown shape."""
    runs_info = runs(para)
    if sum(len(text_of(r[2])) for r in runs_info) != len(text_of(para)):
        return None
    flags = _caption_field_run_flags(para)
    style = _para_style(para)
    mask = []
    for (_r0, _r1, run), in_field in zip(runs_info, flags):
        state = None if in_field else _run_format_state(styles, style, run)
        mask.extend([state] * len(text_of(run)))
    return mask


def formatting_island_rows(paras: list, styles: dict, doc: str, row,
                           ref_flags=None) -> None:
    """FMT-T10g/h: enumerate character/word/sentence formatting islands.

    `FMT-T10g` is the high-confidence accident: a formatting boundary inside an
    alphanumeric token (part of a word is bold/italic/underlined/re-sized) or a
    punctuation/symbol-only span whose formatting differs from the paragraph.
    `FMT-T10h` reports every other direct-formatting island (a whole word,
    phrase or sentence with different formatting) so the guided review can judge
    whether that emphasis is intentional. Journal-title italics and the
    caption-label run are conventional and are not reported as FMT-T10h, but a
    partial-word/punctuation accident inside them is still FMT-T10g. Rows whose
    only difference is super/subscript are downgraded to the advisory rule,
    because legitimate citation/chemical notation uses that property.
    """
    ref_flags = list(ref_flags or ())

    def _is_ref(idx: int) -> bool:
        return bool(idx < len(ref_flags) and ref_flags[idx])

    for idx, (_p0, _p1, para) in enumerate(paras):
        text = text_of(para)
        if not text.strip():
            continue
        mask = _paragraph_format_mask(para, styles)
        if mask is None:
            continue
        counts = Counter(state for state in mask if state is not None)
        if len(counts) < 2:
            continue
        dominant = counts.most_common(1)[0][0]
        segments, start = [], 0
        for i in range(1, len(text) + 1):
            if i == len(text) or mask[i] != mask[start]:
                segments.append((start, i, mask[start]))
                start = i
        caption_label_end = None
        mcap = FIGURE_CAPTION_RE.match(text) or TABLE_CAPTION_RE.match(text)
        if mcap is not None:
            caption_label_end = mcap.end()
        for start, end, state in segments:
            if state is None or state == dominant:
                continue
            seg = text[start:end]
            if not seg.strip():
                continue
            partial = ((start > 0 and mask[start - 1] is not None
                        and text[start - 1].isalnum() and seg[0].isalnum())
                       or (end < len(text) and mask[end] is not None
                           and text[end - 1].isalnum() and text[end].isalnum()))
            punct_only = not any(ch.isalnum() for ch in seg)
            # Super/subscript is a convention only when it is the WHOLE
            # difference between this span and the dominant formatting. A span
            # that is also bold/italic/etc. must still reach FMT-T10g/FMT-T10h.
            _symmetric = set(state) ^ set(dominant)
            _vert_only = bool(_symmetric) and all(
                p in ("sup", "sub") or str(p).startswith("vert=")
                for p in _symmetric)
            _state_vert = _state_has_vert(state)
            _neighbor_vert = (
                (start > 0 and _state_has_vert(mask[start - 1]))
                or (end < len(text) and _state_has_vert(mask[end])))
            # A superscript citation marker directly abutting a word makes an
            # alnum boundary that is not a split inside the word; keep that
            # original neighbour guard unless this run itself carries the
            # vertical property (and possibly another accidental property).
            _boundary_vert_only = _vert_only or (_neighbor_vert and not _state_vert)
            high_confidence = ((partial and not _boundary_vert_only)
                               or (punct_only and not _boundary_vert_only
                                   and _state_emphatic(state)))
            if high_confidence:
                row("FMT-T10g", "low", f"p{idx}",
                    (f"{'partial-word' if partial else 'punctuation/symbol-only'} "
                     f"formatting island {seg[:80]!r} carries "
                     f"{_format_state_text(state)} while the paragraph's dominant "
                     f"formatting is {_format_state_text(dominant)}"),
                    ("a formatting boundary may not split a word and a punctuation "
                     "or symbol may not be the only formatted character; remove the "
                     "accidental character formatting and restore the surrounding run"))
                continue
            # The advisory inventory stays broad but drops a conventional
            # property only when it is the WHOLE difference: a numeric
            # super/subscript marker, an italic journal title, the bold caption
            # label/panel letter, or the bold volume-number fields of reference
            # entries. A second accidental property on the same span (e.g. a
            # journal title that is also bold) still reaches the row.
            if _vert_only and re.fullmatch(r"[\d,*\s]+", seg):
                continue
            # A span with NO direct formatting is not a direct-formatting
            # island. When formatted text is the paragraph's majority,
            # otherwise ordinary punctuation/words (e.g. the plain colon after
            # a bold label) would be reported as "carries no direct formatting".
            if not state:
                continue
            diff = set(state) - set(dominant)
            journal_emphasis = ("italic" in diff
                                and all(prop == "italic" or prop.startswith("style=")
                                        for prop in diff))
            if journal_matches(seg) and journal_emphasis:
                continue
            # Reference lists conventionally italicise the journal title and
            # bold the volume number; neither is an accident. Anything else in
            # a reference entry (a bold author word, an underlined DOI, a stray
            # italic punctuation) still reaches the row.
            if _is_ref(idx) and journal_emphasis:
                continue
            if _is_ref(idx) and diff == {"bold"} and re.fullmatch(r"[\d,\s]+", seg):
                continue
            if caption_label_end is not None and diff == {"bold"}:
                if end <= caption_label_end:
                    continue
                if re.fullmatch(r"\s*[A-Za-z](?:\s*[,\u2013\u2014-]\s*[A-Za-z])*"
                                r"\s*,?\s*", seg):
                    continue
            row("FMT-T10h", "low", f"p{idx}",
                (f"direct-formatting island {seg[:100]!r} carries "
                 f"{_format_state_text(state)} while the paragraph's dominant "
                 f"formatting is {_format_state_text(dominant)}"),
                ("an accidental bold/italic/underline/strike/colour/highlight/font"
                 "/size on a character, punctuation, word or sentence is a defect; "
                 "confirm this emphasis is deliberate (caption labels, panel letters "
                 "and reference journal titles are conventional)"))


def paragraph_font_size_style_rows(paras: list, styles: dict, doc: str, row,
                                    in_table=None, in_text_box=None,
                                    title_block_end=None) -> None:
    """FMT-T10k: a whole-paragraph font/size outlier.

    A group of paragraphs in one style is compared with its own majority when
    one exists (a consistent document-wide direct size, such as a cover letter
    set at 12 pt, is therefore not flagged paragraph by paragraph). With no
    sibling majority, or for a single paragraph, the paragraph style's own
    effective font/size is the fallback baseline. Run-level islands are already
    FMT-T10h; this is the whole-paragraph value.
    """
    in_table = set(in_table or ())
    in_text_box = set(in_text_box or ())
    items = []
    for idx, (_p0, _p1, para) in enumerate(paras):
        if idx in in_table or idx in in_text_box:
            continue
        if title_block_end is not None and idx <= title_block_end:
            continue
        text = text_of(para)
        if not text.strip() or LEGEND_RE.match(text) or TABLE_CAPTION_RE.match(text) \
                or FIGURE_CAPTION_RE.match(text):
            continue
        style = _para_style(para) or "Normal"
        if style == "Caption":
            continue
        base_font = style_doc_attr(styles, style, "font")
        base_sz = style_doc_attr(styles, style, "sz")
        flags = _caption_field_run_flags(para)
        counts = Counter()
        for (_r0, _r1, run), in_field in zip(runs(para), flags):
            rtext = text_of(run)
            if in_field or not rtext:
                continue
            font = _run_font(run) or base_font
            sizes = _run_sizes(run)
            size = sizes[0] if sizes else base_sz
            counts[(font, str(size) if size is not None else None)] += len(rtext)
        if not counts:
            continue
        dom_font, dom_size = counts.most_common(1)[0][0]
        items.append({"idx": idx, "style": style, "font": dom_font, "size": dom_size,
                      "base_font": base_font, "base_sz": base_sz})
    groups = defaultdict(list)
    for item in items:
        groups[item["style"]].append(item)
    for style, members in sorted(groups.items()):
        pair_counts = Counter((m["font"], m["size"]) for m in members)
        baseline = None
        source = ""
        if len(members) >= 2:
            majority, count = pair_counts.most_common(1)[0]
            if count * 2 > len(members):
                baseline = majority
                source = (f"{count} of {len(members)} paragraphs in this style")
        if baseline is None:
            base_font = members[0]["base_font"]
            base_sz = members[0]["base_sz"]
            if base_font is None and base_sz is None:
                continue
            baseline = (base_font, base_sz)
            source = "the paragraph style"
        for item in members:
            font_bad = (baseline[0] is not None
                        and (item["font"] or "").lower() != str(baseline[0]).lower())
            size_bad = (baseline[1] is not None
                        and (item["size"] or "") != str(baseline[1]))
            if not (font_bad or size_bad):
                continue
            row("FMT-T10k", "low", f"p{item['idx']}",
                (f"style {style!r}: the paragraph's dominant font/size "
                 f"({item['font'] or 'inherited'}/{item['size'] or 'inherited'}) "
                 f"differs from {source} "
                 f"({baseline[0] or 'inherited'}/{baseline[1] or 'inherited'})"),
                ("the paragraph style owns the base font family and size and the "
                 "paragraph majority owns a consistent override; confirm a deliberate "
                 "whole-paragraph font/size change and otherwise restore the baseline"))


def paragraph_format_drift_rows(paras: list, styles: dict, doc: str, row,
                                ref_flags=None, in_table=None, in_text_box=None,
                                title_block_end=None) -> None:
    """FMT-T10i: a whole paragraph's base character formatting drifts from its style siblings.

    The style owns the typography. A paragraph displaying a different dominant
    run-format state (for example the whole paragraph italic, bold, a different
    font or size) from the majority of paragraphs in the same paragraph style is
    an outlier the guided review must inspect: it may be intentional (a block
    quote) or an accidental whole-paragraph reformat.
    """
    ref_flags = list(ref_flags or [])
    in_table = set(in_table or ())
    in_text_box = set(in_text_box or ())
    groups = defaultdict(list)
    for idx, (_p0, _p1, para) in enumerate(paras):
        text = text_of(para).strip()
        if not text or len(text.split()) < 8 or not para.strip():
            continue
        if title_block_end is not None and idx <= title_block_end:
            continue
        style = _para_style(para)
        if LEGEND_RE.match(text) or TABLE_CAPTION_RE.match(text) \
                or FIGURE_CAPTION_RE.match(text):
            container = "caption"
        elif idx < len(ref_flags) and ref_flags[idx]:
            container = "reference"
        elif idx in in_table:
            container = "table"
        elif idx in in_text_box:
            container = "textbox"
        else:
            container = "body"
        mask = _paragraph_format_mask(para, styles)
        if mask is None:
            continue
        states = Counter(s for s in mask if s is not None)
        if not states:
            continue
        groups[(style or "(body)", container)].append(
            (idx, states.most_common(1)[0][0]))
    for (style, container), members in sorted(groups.items()):
        if len(members) < 3:
            continue
        seen = Counter(state for _idx, state in members)
        majority, count = seen.most_common(1)[0]
        if count * 2 <= len(members) or len(seen) < 2:
            continue
        for idx, state in members:
            if state == majority:
                continue
            row("FMT-T10i", "low", f"p{idx}",
                (f"style {style!r} ({container}): p{idx} has dominant character formatting "
                 f"{_format_state_text(state)} while {count} of {len(members)} "
                 f"paragraphs in this style use {_format_state_text(majority)}"),
                ("the paragraph style owns the base character formatting; confirm a "
                 "whole-paragraph emphasis/font/size change is intentional (for example "
                 "a block quote) and otherwise align it with the style"))


def _fill_field_rpr_mask(mask: list) -> list:
    """Replace field positions' None with the nearest non-field signature.

    Field result characters keep their own runs and are never rewritten; the
    fill only gives the text-alignment mapper a harmless value across a field
    so a later body character does not inherit a spurious field superscript.
    """
    out = list(mask)
    last = None
    prev = []
    for value in out:
        if value is not None:
            last = value
        prev.append(last)
    nxt = None
    for i in range(len(out) - 1, -1, -1):
        if out[i] is not None:
            nxt = out[i]
        elif prev[i] is not None:
            out[i] = prev[i]
        elif nxt is not None:
            out[i] = nxt
    return out


def _map_rpr_mask(base_text: str, base_mask: list, cand_text: str) -> list:
    """Carry per-character rPr signatures from a base text onto candidate text."""
    target = [""] * len(cand_text)
    sm = difflib.SequenceMatcher(None, base_text, cand_text, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            target[j1:j2] = base_mask[i1:i2]
        elif tag in ("replace", "insert"):
            span = i2 - i1
            for k in range(j2 - j1):
                if span:
                    idx = i1 + min(span - 1, int(k * span / max(1, j2 - j1)))
                else:
                    idx = i1 - 1 if i1 > 0 else i1
                target[j1 + k] = base_mask[idx] if 0 <= idx < len(base_mask) else ""
    return target


def _run_with_rpr(run: str, sig: str) -> str:
    """`run` with its direct `w:rPr` replaced by `sig` (or removed when empty)."""
    if "<w:rPrChange" in run:
        return run
    rpr = rpr_of(run)
    if not sig:
        if rpr is None:
            return run
        return re.sub(r"<w:rPr(?=[\s/>])[^>]*/>|<w:rPr(?=[\s/>])[^>]*>.*?</w:rPr\s*>",
                      "", run, count=1, flags=re.S)
    new_rpr = "<w:rPr>" + sig + "</w:rPr>"
    if rpr is not None:
        return run.replace(rpr, new_rpr, 1)
    open_tag = re.match(r"<w:r(?=[\s/>])[^>]*>", run)
    if open_tag is None:
        return run
    return run[:open_tag.end()] + new_rpr + run[open_tag.end():]


def _rewrite_run_rpr_segments(run: str, items: list) -> str:
    """`run` with (start, end, signature) segments applied from the end.

    Iterative for the same deep-paragraph reason as the bold-mask rewriter.
    """
    if not items:
        return run
    current = run
    suffix_parts = []
    for start, end, sig in reversed(items):
        pieces = split_run_text_span(current, start, end)
        if pieces is None:
            continue
        head, middle, tail = pieces
        suffix_parts.append(tail)
        suffix_parts.append(_run_with_rpr(middle, sig))
        current = head
    return current + "".join(reversed(suffix_parts))


def _rewrite_paragraph_rpr_mask(para: str, target_mask: list) -> str:
    """`para` with text runs restored to `target_mask`, field runs untouched."""
    runs_info = runs(para)
    if sum(len(text_of(r[2])) for r in runs_info) != len(text_of(para)):
        return para
    flags = _caption_field_run_flags(para)
    pos, edits = 0, []
    for (_r0, _r1, run), in_field in zip(runs_info, flags):
        rtext = text_of(run)
        if not rtext or in_field:
            pos += len(rtext)
            continue
        local = [str(sig or "") for sig in target_mask[pos:pos + len(rtext)]]
        current = _run_rpr_signature(run)
        pos += len(rtext)
        if all(sig == current for sig in local):
            continue
        items, start = [], 0
        for i in range(1, len(rtext) + 1):
            if i == len(rtext) or local[i] != local[start]:
                items.append((start, i, local[start]))
                start = i
        new_run = _rewrite_run_rpr_segments(run, items)
        if new_run != run:
            edits.append((_r0, _r1, new_run))
    return apply_edits(para, edits) if edits else para


_MAX_PAIRWISE_PARAGRAPH_PAIRS = 400


def _paragraph_word_set(text: str) -> set:
    """Lower-case word/number token set used by the large-block mapper."""
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _word_set_jaccard(left: set, right: set) -> float:
    if left == right:
        return 1.0
    if not left or not right:
        return 0.0
    inter = len(left & right)
    if not inter:
        return 0.0
    return inter / (len(left) + len(right) - inter)


def _map_paragraph_indices(base_paras: list, cand_paras: list) -> dict:
    """candidate-paragraph index -> base-paragraph index, by text alignment.

    Unique exact texts are paired BEFORE the sequence pass, so an unchanged
    paragraph moved by a structural rewrite is anchored by its own content and
    cannot be pre-empted by a positional replacement. The sequence pass then
    pairs changed paragraphs: a small replace block uses SequenceMatcher, while
    a large block (a rewrite of many consecutive paragraphs) uses token overlap
    with a linear/local scan so the pass stays O(n), not O(n^2). Inserted or
    deleted paragraphs stay unmapped instead of being compared with an unrelated
    neighbour.
    """
    base_texts = [text_of(p[2]) for p in base_paras]
    cand_texts = [text_of(p[2]) for p in cand_paras]
    base_by_text = defaultdict(list)
    cand_by_text = defaultdict(list)
    for bi, btext in enumerate(base_texts):
        base_by_text[btext].append(bi)
    for ci, ctext in enumerate(cand_texts):
        cand_by_text[ctext].append(ci)
    mapping = {}
    for text, cis in cand_by_text.items():
        bis = base_by_text.get(text, [])
        if len(cis) == 1 and len(bis) == 1:
            mapping[cis[0]] = bis[0]
    used_base = set(mapping.values())
    # Anchor the aligned common prefix/suffix in O(n). This covers the usual
    # "same document with a local change" case even when many paragraphs are
    # repeated strings (empty spacers, boilerplate), so the sequence pass only
    # has to align the changed middle.
    _p = 0
    while _p < min(len(base_texts), len(cand_texts)) \
            and base_texts[_p] == cand_texts[_p]:
        if ((_p in mapping and mapping[_p] != _p)
                or (_p in used_base and _p not in mapping)):
            break
        if _p not in mapping:
            mapping[_p] = _p
            used_base.add(_p)
        _p += 1
    _bi, _ci = len(base_texts) - 1, len(cand_texts) - 1
    while _bi >= 0 and _ci >= 0 and base_texts[_bi] == cand_texts[_ci]:
        if ((_ci in mapping and mapping[_ci] != _bi)
                or (_bi in used_base and mapping.get(_ci) != _bi)):
            break
        if _ci not in mapping:
            mapping[_ci] = _bi
            used_base.add(_bi)
        _bi -= 1
        _ci -= 1
    # `autojunk=True` matters here: with many repeated paragraph strings (empty
    # spacers, repeated boilerplate) the list-level SequenceMatcher is O(n^2)
    # with all elements "popular" and no junk allowed. The exact-text pre-pass
    # and aligned prefix/suffix above still anchor unchanged paragraphs.
    sm = difflib.SequenceMatcher(None, base_texts, cand_texts, autojunk=True)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(j2 - j1):
                ci, bi = j1 + k, i1 + k
                if ci in mapping or bi in used_base:
                    continue
                mapping[ci] = bi
                used_base.add(bi)
        elif tag == "replace":
            base_idx = [bi for bi in range(i1, i2) if bi not in used_base]
            cand_idx = [ci for ci in range(j1, j2) if ci not in mapping]
            if not base_idx or not cand_idx:
                continue
            if len(base_idx) * len(cand_idx) <= _MAX_PAIRWISE_PARAGRAPH_PAIRS:
                pairs = []
                for bi in base_idx:
                    for ci in cand_idx:
                        ratio = difflib.SequenceMatcher(
                            None, base_texts[bi], cand_texts[ci],
                            autojunk=False).ratio()
                        if ratio >= 0.5:
                            pairs.append((ratio, bi, ci))
                used_b = set(used_base)
                used_c = set(mapping)
                for _ratio, bi, ci in sorted(pairs, reverse=True):
                    if bi not in used_b and ci not in used_c:
                        mapping[ci] = bi
                        used_b.add(bi)
                        used_c.add(ci)
                        used_base.add(bi)
            else:
                # A large replace block must not become O(n^2) SequenceMatcher
                # calls (e.g. a structural rewrite that changes every
                # paragraph). Use token overlap with a linear/local scan; the
                # exact-text pre-pass/fallback still anchors every unchanged
                # paragraph, including a moved one.
                base_sets = {bi: _paragraph_word_set(base_texts[bi])
                             for bi in base_idx}
                cand_sets = {ci: _paragraph_word_set(cand_texts[ci])
                             for ci in cand_idx}
                if len(base_idx) == len(cand_idx):
                    for bi, ci in zip(base_idx, cand_idx):
                        if _word_set_jaccard(base_sets[bi], cand_sets[ci]) >= 0.5:
                            mapping[ci] = bi
                            used_base.add(bi)
                else:
                    for k, ci in enumerate(cand_idx):
                        expected = k * len(base_idx) // max(1, len(cand_idx))
                        best = None
                        for pos in range(max(0, expected - 3),
                                         min(len(base_idx), expected + 4)):
                            bi = base_idx[pos]
                            if bi in used_base:
                                continue
                            ratio = _word_set_jaccard(base_sets[bi], cand_sets[ci])
                            if ratio >= 0.5 and (best is None or ratio > best[0]):
                                best = (ratio, bi)
                        if best is not None:
                            mapping[ci] = best[1]
                            used_base.add(best[1])
    # Keep the unique exact-text fallback for any pair the sequence pass left
    # unmatched (duplicates can become unique after removals).
    used_base = set(mapping.values())
    base_by_text = {}
    for bi, btext in enumerate(base_texts):
        if bi not in used_base:
            base_by_text.setdefault(btext, []).append(bi)
    cand_by_text = {}
    for ci, ctext in enumerate(cand_texts):
        if ci not in mapping:
            cand_by_text.setdefault(ctext, []).append(ci)
    for ctext, cis in cand_by_text.items():
        bis = base_by_text.get(ctext, [])
        if len(cis) == 1 and len(bis) == 1:
            mapping[cis[0]] = bis[0]
    return mapping


_REWRITE_STRUCTURE_TAGS = (
    "w:hyperlink", "w:drawing", "w:pict", "w:object", "w:bookmarkStart",
    "w:bookmarkEnd", "w:footnoteReference", "w:endnoteReference",
    "w:commentReference", "w:sdt", "w:fldChar", "w:fldSimple", "w:instrText",
    "w:br", "w:tab", "w:sym", "w:noBreakHyphen", "w:softHyphen", "w:ins", "w:del",
    "w:pPr", "w:numPr",
)


def restore_paragraph_run_formatting(base_path, doc_path, out_path=None,
                                     aggressive: bool = False) -> dict:
    """Restore direct run formatting that a flattened edit lost.

    The caption repair handles the label/body weight case; this generalizes the
    same base alignment to EVERY character property (italic, bold, font size,
    superscript, character style, ...). It only acts on a paragraph where the
    base's non-field text carries more than one direct-rPr signature and the
    candidate's non-field text is uniform -- the signature of a rebuild that
    gave every replacement run one rPr. `aggressive=True` (the rewrite stage)
    restores every such flattening, so inline emphasis the rewrite dropped is
    put back. The conservative mode (other stages) requires the uniform
    signature to equal the base's first-run signature AND that first-run
    signature to be a minority of the base text, which catches a bold lead-in
    spread over the paragraph without reverting a deliberate whole-paragraph
    formatting normalization.

    Live Zotero/complex fields are excluded and stay byte-identical. Returns
    `{"changed", "fixed": [...], "unrepaired": [...]}`; a paragraph the detector
    sees but cannot safely rewrite is reported in `unrepaired` instead of being
    silently counted clean.
    """
    base_path, doc_path = Path(base_path), Path(doc_path)
    out_path = Path(out_path) if out_path is not None else doc_path
    with zipfile.ZipFile(base_path) as zb, zipfile.ZipFile(doc_path) as zd:
        base_xml = ooxml_part_text(zb.read("word/document.xml"))
        doc_xml = ooxml_part_text(zd.read("word/document.xml"))
    base_paras = paragraphs(base_xml)
    cand_paras = paragraphs(doc_xml)
    mapping = _map_paragraph_indices(base_paras, cand_paras)
    edits, fixed, unrepaired = [], [], []
    structure_lost = []
    if aggressive:
        for ci, bi in sorted(mapping.items()):
            b_para = base_paras[bi][2]
            c_para = cand_paras[ci][2]
            for tag in _REWRITE_STRUCTURE_TAGS:
                before = len(re.findall(rf"<{tag}(?=[\s/>])", b_para))
                after = len(re.findall(rf"<{tag}(?=[\s/>])", c_para))
                if before > after:
                    structure_lost.append({"paragraph": ci, "tag": tag,
                                           "before": before, "after": after})
    for ci, bi in sorted(mapping.items()):
        base_para = base_paras[bi][2]
        cand_para = cand_paras[ci][2]
        base_text = text_of(base_para)
        cand_text = text_of(cand_para)
        if len(base_text) < 20 or len(cand_text) < 20:
            continue
        if difflib.SequenceMatcher(None, base_text, cand_text,
                                   autojunk=False).ratio() < 0.5:
            continue
        base_mask = _paragraph_rpr_mask(base_para)
        cand_mask = _paragraph_rpr_mask(cand_para)
        if base_mask is None or cand_mask is None:
            continue
        base_non = [sig for sig in base_mask if sig is not None]
        cand_non = [sig for sig in cand_mask if sig is not None]
        if len(base_non) < 20 or len(cand_non) < 20:
            continue
        base_sigs, cand_sigs = set(base_non), set(cand_non)
        if not aggressive:
            if len(base_sigs) < 2 or len(cand_sigs) != 1:
                continue
            uniform = next(iter(cand_sigs))
            first_sig = _paragraph_first_text_signature(base_para)
            if first_sig is None or uniform != first_sig:
                continue
            if base_non.count(first_sig) / len(base_non) >= 0.5:
                continue
        filled = _fill_field_rpr_mask(base_mask)
        target = _map_rpr_mask(base_text, filled, cand_text)
        nonfield_positions = [i for i, sig in enumerate(cand_mask) if sig is not None]
        changed_chars = sum(1 for i in nonfield_positions
                            if str(target[i] or "") != str(cand_mask[i] or ""))
        if changed_chars == 0:
            continue
        new_para = _rewrite_paragraph_rpr_mask(cand_para, target)
        if new_para != cand_para:
            edits.append((cand_paras[ci][0], cand_paras[ci][1], new_para))
            fixed.append({"paragraph": ci, "style": _para_style(cand_para),
                          "changed_chars": changed_chars,
                          "variants": [len(base_sigs), len(cand_sigs)]})
        else:
            unrepaired.append({"paragraph": ci, "style": _para_style(cand_para),
                               "changed_chars": changed_chars,
                               "variants": [len(base_sigs), len(cand_sigs)]})
    if not edits:
        return {"changed": False, "fixed": [], "unrepaired": unrepaired,
                "structure_lost": structure_lost,
                "source": str(base_path), "document": str(doc_path)}
    new_xml = apply_edits(doc_xml, edits)
    with zipfile.ZipFile(doc_path) as zd:
        names = zd.namelist()
        parts = {name: zd.read(name) for name in names}
    parts["word/document.xml"] = _ooxml_part_codec(parts["word/document.xml"])[1](new_xml)
    tmp = out_path.with_name(f".{out_path.name}.runfmtfix-{os.getpid()}-{os.urandom(4).hex()}")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in names:
                zout.writestr(name, parts[name])
        os.replace(tmp, out_path)
    finally:
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()
    return {"changed": True, "fixed": fixed, "unrepaired": unrepaired,
            "structure_lost": structure_lost,
            "source": str(base_path), "document": str(out_path)}


def restore_caption_body_weight(base_path, doc_path, out_path=None) -> dict:
    """Restore a caption body's bold weight from `base_path` into `doc_path`.

    A writer that rebuilds a paragraph from its text can inherit the bold
    caption label's `w:rPr` on every replacement run. The scan reports that as
    FMT-T2e against the sibling-caption convention; this baseline-aware repair
    restores the BASE caption's exact per-character bold pattern (so a bold
    panel letter stays bold while the prose becomes roman) and leaves live
    Zotero fields byte-identical. It runs only when the candidate caption body
    is effectively all bold and the base body is not; an intentionally
    all-bold caption convention is never rewritten.

    Returns a JSON-serialisable report; `changed` is false when nothing was
    edited. When `out_path` is omitted the candidate is replaced atomically.
    """
    base_path, doc_path = Path(base_path), Path(doc_path)
    out_path = Path(out_path) if out_path is not None else doc_path
    with zipfile.ZipFile(base_path) as zb, zipfile.ZipFile(doc_path) as zd:
        base_xml = ooxml_part_text(zb.read("word/document.xml"))
        doc_xml = ooxml_part_text(zd.read("word/document.xml"))
        base_styles = parse_styles(zb)
        doc_styles = parse_styles(zd)
    base_by_key = {}
    for _p0, _p1, para in paragraphs(base_xml):
        key = _caption_weight_key(para)
        if key is not None:
            base_by_key.setdefault(key, para)
    paras = paragraphs(doc_xml)
    edits, fixed = [], []
    for pindex, (p0, p1, para) in enumerate(paras):
        key = _caption_weight_key(para)
        if key is None or key not in base_by_key:
            continue
        base_para = base_by_key[key]
        base_text = text_of(base_para)
        cand_text = text_of(para)
        base_match = (FIGURE_CAPTION_RE.match(base_text)
                      or TABLE_CAPTION_RE.match(base_text))
        cand_match = (FIGURE_CAPTION_RE.match(cand_text)
                      or TABLE_CAPTION_RE.match(cand_text))
        if base_match is None or cand_match is None:
            continue
        base_mask = _paragraph_bold_mask(base_para, base_styles)
        cand_mask = _paragraph_bold_mask(para, doc_styles)
        if base_mask is None or cand_mask is None:
            continue
        base_body = base_mask[base_match.end():]
        cand_body = cand_mask[cand_match.end():]
        if len(base_body) < 20 or len(cand_body) < 20:
            continue
        if sum(1 for b in base_body if b) / len(base_body) >= 0.5:
            continue
        if sum(1 for b in cand_body if b) / len(cand_body) < 0.9:
            continue
        target = _map_caption_weight_mask(base_text, base_mask, cand_text)
        new_para = _rewrite_paragraph_bold_mask(para, target, doc_styles)
        if new_para != para:
            edits.append((p0, p1, new_para))
            fixed.append({"caption": key[1], "paragraph": pindex})
    if not edits:
        return {"changed": False, "fixed": [], "source": str(base_path),
                "document": str(doc_path)}
    new_xml = apply_edits(doc_xml, edits)
    with zipfile.ZipFile(doc_path) as zd:
        names = zd.namelist()
        parts = {name: zd.read(name) for name in names}
    parts["word/document.xml"] = _ooxml_part_codec(parts["word/document.xml"])[1](new_xml)
    tmp = out_path.with_name(f".{out_path.name}.captionfix-{os.getpid()}-{os.urandom(4).hex()}")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
            for name in names:
                zout.writestr(name, parts[name])
        os.replace(tmp, out_path)
    finally:
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()
    return {"changed": True, "fixed": fixed, "source": str(base_path),
            "document": str(out_path)}


def _apply_recorded_text_edits(paras: list, by_para: dict) -> list:
    """Apply recorded text edits to paragraph texts in the order they were rewritten.

    Descending by (start, end): a replacement at the same start offset applies
    before a zero-length insertion there, matching rewrite_text_spans (F22).
    """
    expected = list(paras)
    for idx, spans in (by_para or {}).items():
        t = expected[idx]
        for s0, e0, repl in sorted(spans, key=lambda x: (-x[0], -x[1])):
            t = t[:s0] + repl + t[e0:]
        expected[idx] = t
    return expected


def fix_document(xml: str, styles: dict, policy: dict,
                 sizes: dict = None, rels: dict = None) -> tuple:
    """(new_xml, changes, meta) — byte-level edits; rules run in dependency order."""
    changes = []

    # 1. unlink fields first, so run-level fixes stick ---------------------------
    if policy["unlink_zotero_fields"]:
        xml, removed = _unlink_fields(xml)
        if removed:
            changes.append(f"unlinked {removed} field run(s): Zotero citations/bibliography "
                           f"are now plain text (refreshable in the Zotero copy only)")

    # 2. break-only empty paragraph -> pageBreakBefore on the next paragraph ----
    # Table cells and text boxes must keep their paragraphs. A body break
    # moves onto the next body paragraph, even when that paragraph only holds
    # a drawing with a text box.
    manual_breaks = set()
    # No fixed 50-iteration cap: every pass deletes one target (or marks a
    # text-box break manual), so the loop ends when no break-only paragraph
    # remains. The old `range(50)` silently left the rest unrepaired and filed
    # no cap/gap row, so a document with 51+ break-only paragraphs shipped
    # residual explicit page-break paragraphs.
    while True:
        plist = paragraphs(xml, include_empty_hosts=True)
        table_paras = _table_paragraph_indices(xml, plist)
        text_box_paras = _text_box_paragraph_indices(xml, plist)
        excluded = table_paras | text_box_paras
        target = None
        for idx, (p0, p1, para) in enumerate(plist):
            if idx in excluded or idx in manual_breaks:
                continue
            if _break_only_paragraph(para) and "<w:sectPr" not in para:
                # A paragraph that carries a section-break property IS the
                # section boundary: deleting it destroys the section (the
                # following page settings and header/footer references go).
                target = (idx, p0, p1, para)
                break
        if target is None:
            break
        idx, p0, p1, para = target
        edits = [(p0, p1, "")]
        # The page break belongs to the block that comes NEXT in the body. A
        # table/text-box paragraph is not a body paragraph to hand it to: the
        # old `next(... if j not in excluded)` skipped the table and moved the
        # break to the paragraph AFTER it (or deleted the break when none
        # followed), silently moving the table to the previous page. Give the
        # break to the table's first paragraph instead, and leave a text box
        # alone (its interior is not a page-start surface).
        nxt = idx + 1 if idx + 1 < len(plist) else None
        if nxt is not None and nxt in text_box_paras:
            manual_breaks.add(idx)
            changes.append(f"left the page break before the text box at p{idx} "
                           f"for the author (the box's interior is not a page start)")
            continue
        if nxt is not None and nxt in table_paras:
            # The table's first cell paragraph starts the block: the break on it
            # keeps the table on the new page (the next body paragraph is after
            # the table and must not receive it).
            pass
        elif nxt is not None and nxt in excluded:
            nxt = None
        if nxt is not None:
            np0, np1, npara = plist[nxt]
            opening = _PARAGRAPH_PROPERTIES_RE.match(npara)
            ppr = ppr_of(npara[opening.end():]) if opening else None
            existing = _child_element_span(ppr, "pageBreakBefore")
            if existing is None:
                edits.append((np0, np1, insert_into_ppr(npara, "<w:pageBreakBefore/>")))
                changes.append(f"moved the page break onto the following paragraph (was the empty p{idx})")
            elif _PAGE_BREAK_DISABLED_RE.search(ppr[existing[0]:existing[1]]):
                start = np0 + opening.end()
                edits.append((start + existing[0], start + existing[1], "<w:pageBreakBefore/>"))
                changes.append(f"enabled pageBreakBefore on the following paragraph (was the empty p{idx})")
            else:
                # The target already carries the property: a second
                # <w:pageBreakBefore/> is schema-invalid.
                changes.append(f"removed the empty page-break paragraph p{idx} "
                               f"(the following paragraph already has pageBreakBefore)")
        else:
            changes.append(f"removed the trailing break-only paragraph p{idx}")
        xml = apply_edits(xml, edits)

    # 2b. stray empty paragraphs (template-aware) --------------------------------
    # A blank line attached to a heading, or a run beyond the cap, that the
    # venue's own template does NOT prescribe. Deleting an empty paragraph does
    # not change the document text (the fixer's verification compares non-empty
    # paragraph texts), and the prescribed blanks -- the front-matter spacer
    # above the title, the template's own placeholder slots -- are never in the
    # group.
    groups, _prescribed = stray_empty_paragraph_groups(paragraphs(xml), policy, xml)
    drop = sorted({i for indices, _kind in groups for i in indices})
    if drop:
        plist = paragraphs(xml)
        edits = [(plist[i][0], plist[i][1], "") for i in drop if i < len(plist)]
        xml = apply_edits(xml, edits)
        changes.append(f"deleted {len(edits)} stray empty paragraph(s): a blank line "
                       f"next to a heading or beyond the max_empty_paragraph_run cap "
                       f"(template-prescribed blanks kept)")

    # 3. caption/legend blocks ---------------------------------------------------
    # One caption, one paragraph, one spacing, one style (see
    # `caption_block_ranges`): the merge (FMT-T2c) first, so the spacing below
    # runs on the paragraphs the file will actually ship.
    # 3a. the caption's own paragraph style (FMT-T2d) ---------------------------
    plist = paragraphs(xml)
    areas = display_area_kinds(plist)
    blocks = caption_block_ranges(plist, areas, container_spans(xml), xml=xml)
    edits, n = [], 0
    for area_kind in ("figure", "table"):
        members = [x["label"] for x in blocks
                   if x["in_area"] and x["kind"] == area_kind]
        if len(members) < 2:
            continue
        seen = Counter(_para_style(plist[i][2]) for i in members)
        majority, count = seen.most_common(1)[0]
        if len(seen) < 2 or count * 2 <= len(members):
            continue
        for i in members:
            para = plist[i][2]
            if _para_style(para) == majority:
                continue
            pstyle = child_elem(ppr_of(para), "pStyle")
            if pstyle is None:
                # The scanner reports an unstyled minority caption as
                # mechanical, so the fixer must give it a style (or drop the
                # row to editorial); skipping it left the row unfixed and the
                # whole file's repairs were then rejected.
                if majority:
                    edits.append((plist[i][0], plist[i][1],
                                  _set_para_style(para, majority)))
                    n += 1
                continue
            span = _para_child_span(para, "pStyle")
            if span is None:
                continue
            at = plist[i][0] + span[0]
            replacement = f'<w:pStyle w:val="{_xml_attr_value(majority)}"/>' if majority else ""
            edits.append((at, at + (span[1] - span[0]), replacement))
            n += 1
    if edits:
        xml = apply_edits(xml, edits)
        changes.append(f"aligned {n} caption paragraph(s) with the paragraph style "
                       f"their sibling captions in the same area use")

    # 3b. merge multi-paragraph captions (FMT-T2c) ------------------------------
    plist = paragraphs(xml)
    areas = display_area_kinds(plist)
    blocks = caption_block_ranges(plist, areas, container_spans(xml), xml=xml)
    edits, joins, refused = [], [], 0
    for b in blocks:
        if not (b["in_area"] and b["continuations"]):
            continue
        parts = [plist[i] for i in [b["label"]] + b["continuations"]]
        merged = merged_caption_paragraph(parts, styles)
        if merged is None or not b.get("mergeable"):
            refused += 1
            continue
        edits.append((parts[0][0], parts[-1][1], merged))
        joins.append({"label": b["label"], "continuations": b["continuations"],
                      "caption": text_of(parts[0][2]).strip()[:60]})
    joined_baseline = None
    if edits:
        # The verifier compares the flattened document text; the merge turns two
        # paragraphs into one, so it gets the joined baseline of THIS list.
        joined_baseline = _flatten_with_joins([text_of(p[2]) for p in plist], joins)
        xml = apply_edits(xml, edits)
        changes.append(f"merged {len(edits)} multi-paragraph caption(s) into one "
                       f"paragraph" + (f" ({refused} left for the revision arms: a "
                                       f"field, image, revision mark or unusual shape "
                                       f"inside)" if refused else ""))

    # 3c. the caption's line spacing (FMT-T2a/T2b) ------------------------------
    # Rule 3: a caption-spacing rule is applied only when one is RECORDED
    # (0 = none). The pipeline used to impose single spacing on every legend by
    # default, which no venue stated.
    want_sp = None
    want_line = int(policy.get("caption_line") or 0)
    want_space = int(policy.get("caption_space") or 0)
    if want_line or want_space:
        # The two dimensions are independent: the scanner reports whichever is
        # recorded, so the fixer must apply whichever is recorded (0 = no rule).
        _attrs = []
        if want_space:
            _attrs.append(f'w:before="{policy["caption_space"]}"')
            _attrs.append(f'w:after="{policy["caption_space"]}"')
        if want_line:
            _attrs.append(f'w:line="{policy["caption_line"]}"')
            _attrs.append('w:lineRule="auto"')
        want_sp = f'<w:spacing {" ".join(_attrs)}/>'
    plist = paragraphs(xml)
    areas = display_area_kinds(plist)
    blocks = caption_block_ranges(plist, areas, container_spans(xml), xml=xml)
    targets = set()
    for b in blocks:
        targets.add(b["label"])
        if b["in_area"]:
            targets.update(b["continuations"])
    for i, (_, _, para) in enumerate(plist):
        if LEGEND_RE.match(text_of(para)):
            targets.add(i)
    edits, n = [], 0
    for i in (sorted(targets) if want_sp else ()):
        p0, p1, para = plist[i]
        ppr = ppr_of(para)
        if ppr and child_elem(ppr, "spacing"):
            old = child_elem(ppr, "spacing")
            already = (not want_line or attr(old, "line") == str(policy["caption_line"]))
            if want_space:
                already = already and (attr(old, "before") == str(policy["caption_space"])
                                       and attr(old, "after") == str(policy["caption_space"]))
            if not already:
                span = _para_child_span(para, "spacing")
                if span is None:
                    continue
                at = p0 + span[0]
                edits.append((at, at + (span[1] - span[0]), want_sp))
                n += 1
        else:
            # `w:spacing` is late in CT_PPrBase's child sequence: anchoring it
            # after pStyle/keepNext/keepLines alone put it BEFORE an existing
            # numPr/pBdr/shd/tabs, which the schema orders ahead of it (the
            # well-formedness fence cannot see the difference, and the optional
            # `docx validate` may not be installed).
            edits.append((p0, p1, insert_into_ppr(para, want_sp, after=PPR_SPACING_AFTER)))
            n += 1
    if edits:
        xml = apply_edits(xml, edits)
        _desc = []
        if want_line:
            _desc.append(f"line={policy['caption_line']}")
        if want_space:
            _desc.append(f"before/after={policy['caption_space']}")
        changes.append(f"unified figure-legend spacing on {n} caption paragraph(s) "
                       f"({', '.join(_desc)})")

    # 4. heading keepNext (+ optional size alignment) ---------------------------
    edits, kept, aligned = [], 0, 0
    for idx, (p0, p1, para) in enumerate(paragraphs(xml)):
        ppr = ppr_of(para)
        style = ppr_style(ppr)
        if not _style_kind(style):
            continue
        new_para = para
        if policy["heading_keep_with_next"] and not is_on(ppr, "keepNext"):
            # `keepNext` precedes `keepLines` in CT_PPr; inserting both after an
            # existing `keepLines` put the pair out of order and duplicated the
            # element. When keepLines is already there, add only keepNext.
            live = child_elem(ppr, "keepNext")
            if live is not None:
                # `<w:keepNext w:val="0"/>` is explicitly OFF: flip it on in
                # place instead of adding a duplicate element. Splice the LIVE
                # child's span: `str.replace(live, ...)` replaced the first
                # identical text, which can be an earlier commented-out copy, so
                # the live property stayed off and the re-scan rejected the file
                # (F030). `_para_child_span` is the comment-aware reader used by
                # the other property repairs.
                span = _para_child_span(para, "keepNext")
                if span is None:
                    continue
                new_para = para[:span[0]] + "<w:keepNext/>" + para[span[1]:]
            else:
                element = ("<w:keepNext/>" if ppr and "<w:keepLines" in ppr
                           else "<w:keepNext/><w:keepLines/>")
                new_para = insert_into_ppr(new_para, element, after=("pStyle",))
            kept += 1
        if policy["align_heading_sizes"]:
            want = style_sz(styles, style)
            if want:
                for _, _, run in runs(new_para):
                    rpr = rpr_of(run)
                    if elem_val(rpr, "sz") and elem_val(rpr, "sz") != want:
                        new_run = run.replace(
                            rpr, re.sub(r"<w:sz(?=[\s/>])[^>]*/>", "", rpr), 1)
                        new_para = new_para.replace(run, new_run, 1)
                        aligned += 1
        if new_para != para:
            edits.append((p0, p1, new_para))
    if edits:
        xml = apply_edits(xml, edits)
        if kept:
            changes.append(f"added keepNext/keepLines to {kept} heading(s)")
        if aligned:
            changes.append(f"aligned {aligned} heading run size(s) with their heading style")

    # 5. title-page header ------------------------------------------------------
    if policy["title_page_header"] == "suppress":
        # SECT_READ_RE is the reader that also matches a legal self-closing
        # `<w:sectPr .../>`; the old non-greedy pattern ran past it to the NEXT
        # section's closing tag, so a self-closing first section never got its
        # w:titlePg added.
        s = next(SECT_READ_RE.finditer(_mask_noncontent(xml)), None)
        # Blank w:sectPrChange (length-preserving) before deciding: its nested
        # w:sectPr is the OLD section, so a w:titlePg/headerReference there is
        # not live. The scanner reads through first_section_props (which does
        # the same); without this the fixer believed an old titlePg was live,
        # added nothing, and then rejected its own re-scan (F074).
        body = _strip_sect_changes(s.group(0)) if s is not None else ""
        if s is not None and "<w:headerReference" in body \
                and not is_on(body, "titlePg"):
            live_title = elem(body, "titlePg")
            if live_title is not None:
                # Explicitly OFF: turn it on in place.
                at = s.start() + body.find(live_title)
                xml = apply_edits(xml, [(at, at + len(live_title), "<w:titlePg/>")])
            elif body.rstrip().endswith("/>"):
                # A legal self-closing (empty) section has no closing tag to
                # insert before: expand it, or the splice lands OUTSIDE the
                # element and the scanner keeps reporting FMT-S3 while the fixer
                # believes it repaired it.
                head = body.rstrip()[:-2].rstrip() + ">"
                xml = apply_edits(xml, [(s.start(), s.end(), head + "<w:titlePg/></w:sectPr>")])
            else:
                close = re.search(r"</w:sectPr\s*>", body)
                if close is None:
                    # No live close to splice before: refuse the edit rather
                    # than insert at -1 (which corrupts the preceding element).
                    return doc_xml
                at = s.start() + close.start()
                # CT_SectPr's ordered tail after titlePg: textDirection,
                # bidi, rtlGutter, docGrid, printerSettings. Looking only for
                # the last two put titlePg after textDirection/bidi/rtlGutter,
                # where Word reads the section as schema-invalid.
                for tag in ("textDirection", "bidi", "rtlGutter", "docGrid",
                            "printerSettings"):
                    t = body.find(f"<w:{tag}")
                    if t != -1:
                        at = min(at, s.start() + t)
                xml = apply_edits(xml, [(at, at, "<w:titlePg/>")])
            changes.append("added w:titlePg: the running head no longer prints on page 1")

    # 6. unintended italics (title block, italic 'et al.' outside fields) -------
    plist = paragraphs(xml)
    step6_is_ref = _reference_para_flags(plist)
    franges = field_ranges(xml)
    title_end = None
    for i, (_, _, p) in enumerate(plist):
        if re.match(r"^\s*(abstract|summary)\s*:?\s*$", text_of(p), re.I):
            title_end = i
            break
    edits, n = [], 0
    for idx, (p0, p1, para) in enumerate(plist):
        text = text_of(para)
        style = para_style(para)
        block = (title_end is not None and idx < title_end
                 and re.search(r"@|Correspondence|ORCID", text, re.I))
        for r0, r1, run in runs(para):
            rtext = text_of(run)
            if not rtext.strip():
                continue
            rpr = rpr_of(run)
            # Revision history is not live formatting: an rPrChange that holds
            # <w:i/> must not make a roman run enter the repair branch.
            if not (is_on(live_rpr(rpr), "i") or is_on(live_rpr(rpr), "iCs")):
                continue
            in_field_run = bool(in_field(franges, p0 + r0))
            if in_field_run and not policy["unlink_zotero_fields"]:
                continue                      # reported as style-field, never silently "fixed"
            if block or (step6_is_ref[idx] and re.search(r"\bet\s+al\.", rtext)):
                if rpr:
                    # Clear the emphasis on the LIVE rPr only; the revision
                    # record stays byte-identical (the helper splits rPrChange).
                    new_rpr, changed = _rpr_set_emphasis(rpr, False)
                    if changed:
                        edits.append((p0 + r0, p0 + r1, run.replace(rpr, new_rpr, 1)))
                        n += 1
    if edits:
        xml = apply_edits(xml, edits)
        changes.append(f"removed {n} unintended italic run(s) (title/correspondence block, "
                       f"italic 'et al.')")

    # 6b. journal emphasis: one treatment for a journal title in each region ----
    # This is the fix for the class the direct-rPr check could not see: an italic
    # that comes from a character style (Word's "Emphasis"), a journal emphasised
    # in some sentences and not others, and an emphasis span that runs on over
    # ordinary words ("Nature Methods and other leading journals").
    policy_j = policy["journal_italics"]
    if policy_j in ("refs-only", "everywhere", "off"):
        edits, flipped = [], 0
        franges = field_ranges(xml)
        step6b_paras = paragraphs(xml)
        step6b_is_ref = _reference_para_flags(step6b_paras)
        for idx, (p0, p1, para) in enumerate(step6b_paras):
            style = para_style(para)
            region = "refs" if step6b_is_ref[idx] else "prose"
            want_italic = (region == "refs" and policy_j in ("refs-only", "everywhere")) \
                or (region == "prose" and policy_j == "everywhere")
            analysis = journal_emphasis_runs(styles, style, para)
            targets = []                      # (r0, r1, run, desired italic)
            continuations = []
            if want_italic:
                targets += [(r0, r1, run, True)
                            for r0, r1, run, names in analysis["roman"]
                            if all(_title_only(text_of(run), n) for n in names)]
                # A continuation may share its run with the title itself. Whole-run
                # de-emphasis made the title roman too; split those runs below.
                continuations = analysis["continuation"]
            else:
                targets += [(r0, r1, run, False)
                            for r0, r1, run, _names in analysis["italic"]]
                targets += [(r0, r1, run, False)
                            for r0, r1, run, _extra, _name in analysis["continuation"]]
            # An italic run that also continues the same emphasis is recorded in
            # BOTH `analysis["italic"]` and `analysis["continuation"]` with the
            # same byte span. Two edits on one span were applied twice: the first
            # lengthened `<w:i/>` into `<w:i w:val="0"/><w:iCs w:val="0"/>`, the
            # second spliced at the stale offsets, the XML no longer parsed and
            # every other repair in the file was lost. One edit per span.
            seen_spans = set()
            for r0, r1, run, want in targets:
                if (r0, r1) in seen_spans:
                    continue
                seen_spans.add((r0, r1))
                if run_is_italic(styles, style, run) == want:
                    continue
                if in_field(franges, p0 + r0):
                    continue                  # field-protected: reported, never silently edited
                new_run = run
                rpr = rpr_of(run)
                new_rpr, changed = _rpr_set_emphasis(rpr, want)
                if rpr is None:
                    open_tag = re.match(r"<w:r(?=[\s/>])[^>]*>", new_run)
                    if open_tag is None:
                        continue
                    new_run = new_run[:open_tag.end()] + new_rpr + new_run[open_tag.end():]
                elif changed:
                    new_run = new_run.replace(rpr, new_rpr, 1)
                if new_run != run:
                    edits.append((p0 + r0, p0 + r1, new_run))
                    flipped += 1
            for r0, r1, run, _extra, _name in continuations:
                if (r0, r1) in seen_spans:
                    continue
                seen_spans.add((r0, r1))
                if in_field(franges, p0 + r0):
                    continue                  # field-protected: reported, never silently edited
                new_run = _romanize_continuation_run(run)
                if new_run is None or new_run == run:
                    continue
                edits.append((p0 + r0, p0 + r1, new_run))
                flipped += 1
        if edits:
            xml = apply_edits(xml, edits)
            changes.append(f"normalized journal emphasis on {flipped} run(s) "
                           f"(policy: journal_italics={policy_j})")

    # 6c. mixed emphasis for the SAME phrase (label italic once, roman once) ----
    # A parenthetical label is not emphasis: the majority treatment wins and a
    # tie resolves to roman. Non-label phrases are reported by the scanner, never
    # silently restyled (a name may legitimately be italic, e.g. a gene).
    _t9a_rows, t9a_fixes = emphasis_consistency(styles, paragraphs(xml))
    if t9a_fixes:
        plist = paragraphs(xml)
        edits, flipped = [], 0

        def _span_list(run: str, items: list) -> str:
            # Several labels can share ONE run: applying each as a separate
            # full-run replacement put both edits at the same (start, end), so
            # only the last survived while the log counted all of them. Work
            # from the END backwards and recurse into the head, so every span is
            # rewritten once, in its own (offset-preserving) piece.
            items = sorted(items, key=lambda it: (it[0], it[1]))
            if not items:
                return run
            a, b, w = items[-1]
            pieces = split_run_text_span(run, a, b)
            if pieces is None:
                return _span_list(run, items[:-1])
            head, middle, tail = pieces
            return _span_list(head, items[:-1]) + _emphasis_run(middle, w) + tail

        # Group by the run span: one edit per (idx, r0, r1).
        groups, order = {}, []
        for idx, r0, r1, want, local in t9a_fixes:
            key = (idx, r0, r1)
            if key not in groups:
                groups[key] = []
                order.append(key)
            groups[key].append((want, local))
        for key in order:
            idx, r0, r1 = key
            p0 = plist[idx][0]
            run = plist[idx][2][r0:r1]
            items = groups[key]
            if any(local is None for _w, local in items):
                want = next(w for w, local in items if local is None)
                if run_is_italic(styles, para_style(plist[idx][2]), run) == want:
                    continue
                new_run = _emphasis_run(run, want)
            else:
                new_run = _span_list(run, [(local[0], local[1], want)
                                           for want, local in items])
            if new_run != run:
                edits.append((p0 + r0, p0 + r1, new_run))
                flipped += 1
        if edits:
            xml = apply_edits(xml, edits)
            changes.append(f"unified {flipped} mixed-emphasis label run(s)")

    # 7. URL/email treatment ----------------------------------------------------
    if policy["url_style"] == "plain":
        edits, n = [], 0
        for m in re.finditer(r"<w:hyperlink(?=[\s>]).*?</w:hyperlink\s*>", xml, re.S):
            block = m.group(0)
            # A legal attribute value may contain `>`; the quote-aware slice is
            # the same one the adjacent `conv` walker uses (R04, the F08 class).
            _open_end = _tag_end(block, 0)
            if _open_end < 0:
                continue
            opening = block[:_open_end + 1]
            # An internal cross-reference (`w:anchor`) or a location in another
            # document (`w:docLocation`) is navigation, not a URL: flattening it
            # destroyed the reference although no FMT-T7 row fired. Read the
            # attributes with the shared parser: a legal `w:anchor = "s1"`
            # (whitespace around `=`) was not the exact substring and the
            # internal link was flattened (F37).
            if attr(opening, "anchor") is not None or attr(opening, "docLocation") is not None:
                continue
            # The opening regex accepts a legal whitespace-closed
            # `</w:hyperlink >`; slicing with `rfind("</w:hyperlink>")` returned
            # -1 for that spelling and dropped the close's `>`, emitting
            # malformed XML (F36).
            _close = re.search(r"</w:hyperlink\s*>", block)
            inner = block[_open_end + 1:_close.start()]
            # Strip only the LIVE rPr segments: `w:rPrChange` is the tracked
            # change's formatting HISTORY and must stay byte-identical (the run
            # loop below splits on it for exactly this reason).
            _segs = re.split(r"(<w:rPrChange\b.*?</w:rPrChange\s*>)", inner, flags=re.S)
            for _si in range(0, len(_segs), 2):
                for _pat in (r"<w:rStyle[^>]*/>", r"<w:color[^>]*/>", r"<w:u[^>]*/>"):
                    _segs[_si] = re.sub(_pat, "", _segs[_si])
            inner = "".join(_segs)
            edits.append((m.start(), m.end(), inner))
            n += 1
        if edits:
            xml = apply_edits(xml, edits)
            changes.append(f"unwrapped {n} hyperlink(s) into plain black text (url_style=plain)")
        # plain runs that carry a URL/email must match: no link style, no colour,
        # no underline, no italic (the correspondence block used dark-grey italic)
        edits, n2 = [], 0
        for p0, _p1, para in paragraphs(xml):
            for r0, _r1, run in runs(para):
                if not URL_RE.search(text_of(run)):
                    continue
                opening = _RUN_PROPERTIES_RE.match(run)
                if opening is None:
                    continue
                rpr = rpr_of(run[opening.end():])
                if rpr is None:
                    continue
                # Strip only the LIVE segments: rPrChange is the tracked
                # change's history and must stay byte-identical.
                _segs = re.split(r"(<w:rPrChange\b.*?</w:rPrChange\s*>)", rpr, flags=re.S)
                for _si in range(0, len(_segs), 2):
                    for tag in ("rStyle", "color", "u", "i", "iCs"):
                        _segs[_si] = re.sub(rf"<w:{tag}(?=[\s/>])[^>]*/>", "", _segs[_si])
                        _segs[_si] = re.sub(
                            rf"<w:{tag}(?=[\s/>])[^>]*>.*?</w:{tag}>", "", _segs[_si],
                            flags=re.S)
                stripped = "".join(_segs)
                if stripped != rpr:
                    # Splice only the property element. A full host run
                    # can enclose other runs being edited in its text box.
                    start = p0 + r0 + opening.end()
                    edits.append((start, start + len(rpr), stripped))
                    n2 += 1
        if edits:
            xml = apply_edits(xml, edits)
            changes.append(f"removed leftover link/colour/italic styling from {n2} URL/email run(s)")

    # 8. quotes / proofing markers ---------------------------------------------
    if policy["quote_style"] in ("straight", "curly"):
        # Characters after which a straight quote OPENS. Anything else closes
        # (letters/digits/.,:;!?)]} and the closing curly quotes). The openers
        # are whitespace, brackets, dashes and the opening curly quotes -- a
        # `("quoted")` must not become `(”quoted”)`, and a nested `"'...'"`
        # must open both.
        quote_openers = frozenset(" \t\n\r\f\v([{<\u2012\u2013\u2014\u2015\u2018\u201c-")

        # A quotation can span several `<w:t>` runs -- Word splits them freely
        # (a spell-check boundary, a language change, a deleted revision) -- so
        # the open/close decision needs the last visible character BEFORE this
        # run, not a flag that restarts at run 1. Restarting per run turned the
        # closing quote of a two-run `"hello` + ` there"` into an opening one,
        # and keying `'` off the `"` state flipped a quoted phrase inside-out
        # (`'quoted'` -> '\u2018quoted\u2018'); the text-identity verifier strips
        # quotes before comparing, so that corruption shipped silently.
        #
        # A `<w:t>` inside a live field RESULT is NOT ordinary text: Word (and
        # Zotero's refresh) regenerates it from the stored item, so rewriting
        # its quote characters changes what the citation/reference currently
        # shows and makes `zotero_field_signature(before) != signature(after)` --
        # the live-field fence then rejects the whole repair although the scan
        # called the row mechanical (F026). Leave those tokens verbatim.
        _quote_field_spans = _field_result_spans(xml)

        def conv(mm, prev_open):
            raw = mm.group(0)
            _open_end = _tag_end(raw, 0)
            open_tag = raw[:_open_end + 1]
            close_tag = raw[raw.rfind("<"):]
            text = _text_token_text(raw)
            if policy["quote_style"] == "curly":
                # An apostrophe inside a word is always a right single quote.
                text = re.sub(r"(?<=\w)'(?=\w)", "\u2019", text)
                out = []
                for ch in text:
                    if ch in "\"'":
                        opening = prev_open
                        out.append(("\u201c" if ch == '"' else "\u2018") if opening
                                   else ("\u201d" if ch == '"' else "\u2019"))
                        # An OPENING quote leaves the next quote free to open
                        # again (nested quotes); a closing one does not.
                        prev_open = opening
                    else:
                        out.append(ch)
                        prev_open = ch in quote_openers
                text = "".join(out)
            else:
                text = (text.replace("\u2019", "'").replace("\u2018", "'")
                        .replace("\u201c", '"').replace("\u201d", '"'))
                if text:
                    prev_open = text[-1] in quote_openers
            return open_tag + esc(text) + close_tag, prev_open

        def _paragraph(xml_frag: str, base: int = 0) -> str:
            """Normalize one paragraph's text runs with state across runs."""
            prev_open = True
            pieces, pos = [], 0
            # XML comments are not text runs: iterating the raw fragment let
            # the quote normalizer rewrite a RETIRED `<w:t>` inside
            # `<!-- ... -->`. `_mask_noncontent` blanks comments (and the
            # unrendered Fallback / tracked deletions) length-preservingly, so
            # the matched offsets still address `xml_frag`.
            masked = _mask_noncontent(xml_frag)
            for mm in TEXT_RE.finditer(masked):
                gap = xml_frag[pos:mm.start()]
                # A tab or a line break starts a new visual line: the next
                # quote opens. (Both live OUTSIDE `<w:t>`, so the text scan
                # alone would keep the previous character's state.)
                if re.search(r"<w:(?:tab|br|cr)(?=[\s/>])", gap):
                    prev_open = True
                pieces.append(gap)
                if in_field_result(_quote_field_spans, base + mm.start(),
                                   base + mm.end()):
                    # The token IS the live result: carry the visible quote
                    # state (so a quote after the field still closes) but copy
                    # the bytes unchanged -- a rewrite would break the fence.
                    for ch in _text_token_text(mm.group(0)):
                        if ch not in "\"'":
                            prev_open = ch in quote_openers
                    pieces.append(mm.group(0))
                    pos = mm.end()
                    continue
                new_frag, prev_open = conv(mm, prev_open)
                pieces.append(new_frag)
                pos = mm.end()
            pieces.append(xml_frag[pos:])
            return "".join(pieces)

        pieces, pos = [], 0
        # `paragraphs()` is nesting-aware: the non-greedy regex ended the outer
        # paragraph at a text box's INNER `</w:p>`, resetting the quote state
        # and turning the outer closing quote into a second opening quote.
        for p0, p1, para in paragraphs(xml):
            pieces.append(xml[pos:p0])
            pieces.append(_paragraph(para, p0))
            pos = p1
        pieces.append(_paragraph(xml[pos:], pos))
        new = "".join(pieces)
        if new != xml:
            xml = new
            changes.append(f"normalized quotation marks (policy: {policy['quote_style']})")
    if policy["strip_proofing_markers"]:
        live_proof = [(m.start(), m.end(), "")
                      for m in PROOFERR_RE.finditer(_mask_noncontent(xml))]
        if live_proof:
            n = len(live_proof)
            xml = apply_edits(xml, live_proof)
            changes.append(f"removed {n} proofing marker(s) (w:proofErr)")

    # 9. text-level consistency: citations / spelling / hyphenation ------------
    # These DO change document text, so each edit is recorded and the fixer's
    # verification proves that nothing beyond the recorded edits moved (the
    # reference list is never rewritten: its titles are quotations).
    # The edits below are enumerated and offset against THIS XML (after the
    # structural fixes and the quote normalisation), so the verification must
    # reconstruct its expectation from the same stage -- reconstructing from the
    # original XML applied them to the wrong paragraphs once a break-only
    # paragraph had been deleted above (and mismatched quotes whenever
    # quote_style also fired).
    text_stage_xml = xml
    text_edits, cit_n, spell_n, hy_n, hyg_n = [], 0, 0, 0, 0
    want_cit = policy["citation_journal_names"] == "drop"
    want_spell = policy["term_spelling"] == "dominant"
    want_hy = policy["term_hyphenation"] == "dominant"
    # This block ALWAYS runs: text hygiene is mechanical and unconditional, and
    # the three consistency rules below are policy-gated (`keep` pre-judge).
    doc_field_results = _field_result_spans(xml)
    bodies = []
    step9_paras = paragraphs(xml)
    step9_texts = [text_of(p[2]) for p in step9_paras]
    # The scanner's ONE reference definition (literal style id, else the
    # numbered entries under an explicit bibliography heading): with a second
    # copy of the fallback here, step 9 could disagree with the FMT-R rules and
    # rewrite reference TITLES ("Colour" -> "Color") even though the module
    # promises the reference list is never rewritten (its titles are quotations).
    step9_is_ref = _reference_para_flags(step9_paras)
    for idx, (p0, p1, para) in enumerate(step9_paras):
        if step9_is_ref[idx]:
            continue
        bodies.append((idx, p0, p1, para, step9_texts[idx]))
    blob = "\n".join(b[4] for b in bodies)
    spell_target = (spelling_minority_targets([b[4] for b in bodies])
                    if want_spell else {})
    hy_target = set()
    # Only an attributive use takes the hyphen. A following function word or
    # finite verb ("the copy number of a locus", "each single cell expressed")
    # starts the noun use, which the rule documents as correct without one. The
    # scanner applies the same exclusion; arming on a noun use made the fixer
    # edit text no FMT-T8e row reported.
    if want_hy:
        for hy, split in HYPHEN_COMPOUNDS:
            if hyphen_attributive_re(hy).search(blob):
                hy_target.add((hy, split))
    edits = []
    for idx, p0, p1, para, text in bodies:
        spans = []
        # A live field's RESULT text is regenerated by Word, so a text edit
        # inside it would be lost on refresh: the scanner reports those rows as
        # field-protected (`fix=style-field`) and the fixer must not apply them
        # (the unlink policy is the one explicit opt-out).
        protected = ([] if policy["unlink_zotero_fields"]
                     else field_result_text_ranges(para, doc_field_results, p0))
        # Text hygiene: a space at a line edge (FMT-P4) and a doubled
        # article/preposition (FMT-G1) are mechanical. Both are recorded
        # below like every other text edit, so the fixer's verification can
        # prove that nothing beyond them moved.
        hygiene = [(sp["start"], sp["end"], sp["repl"])
                   for sp in hygiene_spans(para) if sp["fix"] == "mechanical"]
        if protected:
            hygiene = [h for h in hygiene if not in_field_result(protected, h[0], h[1])]
        spans.extend(hygiene)
        if want_cit:
            for m in CIT_YEAR_JOURNAL.finditer(text):
                if not in_field_result(protected, m.end(2), m.end(3)):
                    spans.append((m.end(2), m.end(3), ""))
            for m in CIT_JOURNAL_YEAR.finditer(text):
                if not in_field_result(protected, m.end(1), m.end(2)):
                    spans.append((m.end(1), m.end(2), ""))
        if want_spell:
            # Decide and edit on PROSE only: a URL/e-mail/code span keeps its
            # own spelling (the shared mask keeps offsets aligned).
            spell_text = spelling_nonprose_mask(text)
            for minority, majority in spell_target.items():
                for m in re.finditer(rf"\b{re.escape(minority)}\b", spell_text, re.I):
                    if in_field_result(protected, m.start(), m.end()):
                        continue
                    _seen = m.group(0)
                    if len(_seen) > 1 and _seen.isupper():
                        rep = majority.upper()      # TUMOUR stays an all-caps form
                    elif _seen[:1].isupper():
                        rep = majority.capitalize()
                    else:
                        rep = majority
                    spans.append((m.start(), m.end(), rep))
        if want_hy:
            for hy, split in hy_target:
                for m in hyphen_attributive_re(split).finditer(text):
                    if in_field_result(protected, m.start(), m.end()):
                        continue
                    # The regex is case-insensitive now; keep the sentence's
                    # capitalization in the replacement ("Single cell" ->
                    # "Single-cell", never "single-cell").
                    rep = hy
                    if m.group(0)[:1].isupper():
                        rep = hy[:1].upper() + hy[1:]
                    spans.append((m.start(), m.end(), rep))
        if not spans:
            continue
        new_para, applied = rewrite_text_spans(para, spans)
        if new_para == para:
            continue
        edits.append((p0, p1, new_para))
        hygiene_set = set(hygiene)
        for s, e, removed, repl in applied:
            text_edits.append((idx, s, e, repl))
            if (s, e, repl) in hygiene_set:
                hyg_n += 1
            elif repl == "":
                cit_n += 1
            elif repl in {h for h, _s in hy_target}:
                hy_n += 1
            else:
                spell_n += 1
    if edits:
        xml = apply_edits(xml, edits)
        bits = []
        if cit_n:
            bits.append(f"dropped the redundant journal name from {cit_n} citation(s)")
        if spell_n:
            bits.append(f"normalized {spell_n} spelling variant(s)")
        if hy_n:
            bits.append(f"hyphenated {hy_n} attributive compound(s)")
        if hyg_n:
            bits.append(f"cleaned {hyg_n} stray-space/doubled-word hygiene instance(s)")
        if bits:
            changes.append("text consistency: " + "; ".join(bits))

    # 10. embedded-image aspect ratio ------------------------------------------
    # The fix runs LAST (it is computed against the final XML); only the
    # drawing's geometry attributes change, never its text.
    if sizes is not None:
        _geo_rows, geo_fixes = drawing_geometry_rows(xml, rels or {}, sizes,
                                                     "stage", policy)
        if geo_fixes:
            xml = apply_edits(xml, geo_fixes)
            changes.append(f"restored the aspect ratio of {len(geo_fixes)} embedded "
                           f"image extent(s) from the image's own pixels")

    # 10b. table geometry (FMT-TB4/TB5) ----------------------------------------
    # The same width repair `repair-layout` performs, applied in the normal fix
    # path. Without it `fix` reported FMT-TB5 as a remaining mechanical rule and
    # rejected its own output (the round-2 neohet Table 3 is the case). The
    # repair changes only w:tblGrid/w:tcW, never text.
    _layout_rows = table_layout_rows(xml, styles, "stage", policy)
    _layout_edits = table_layout_fixes(xml, _layout_rows)
    if _layout_edits:
        xml = apply_edits(xml, _layout_edits)
        changes.append(f"repaired the geometry of {len(_layout_edits)} table(s) "
                       f"(grid/cells and identifier-column widths)")

    return xml, changes, {"text_edits": text_edits, "text_stage_xml": text_stage_xml,
                          "caption_joins": joins, "text_baseline": joined_baseline}


def fix_package(src: Path, out: Path, policy: dict) -> dict:
    # The scanner reports an unreadable package as a FMT-X1 row and never
    # raises; the fixer must fail the same way (a clean `ok: false` report the
    # CLI turns into exit 1) instead of leaking a zip/KeyError traceback. A
    # FIFO/socket/device named as the source would block ZipFile() forever, so
    # a non-regular source is refused before any read.
    src, out = Path(src), Path(out)
    problem = _input_file_problem(src)
    if problem:
        return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                "error": f"unreadable DOCX package: {problem}", "ok": False}
    try:
        with zipfile.ZipFile(src) as probe:
            probe_names = set(probe.namelist())
    except (zipfile.BadZipFile, OSError) as e:
        return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                "error": f"unreadable DOCX package: {type(e).__name__}: {e}", "ok": False}
    if "word/document.xml" not in probe_names:
        return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                "error": "unreadable DOCX package: no word/document.xml", "ok": False}
    # The same contract covers the READ phase: an encrypted entry (RuntimeError),
    # an unsupported compression method, a malformed styles.xml (ParseError) or
    # a non-UTF-8 document.xml must come back as `ok: false`, not a traceback.
    sizes, doc_rels, aux = {}, {}, {}
    try:
        with zipfile.ZipFile(src) as pkg:
            problem = _docx_zip_problem(pkg)
            if problem:
                raise ValueError(problem)
            # A repeated member name is an AMBIGUOUS package: the dict below
            # would silently keep the LAST copy and the fixer would rewrite one
            # of them while reporting success (F029). Refuse it, exactly as the
            # strip/refresh helpers already do.
            problem = _docx_duplicate_member_problem(pkg)
            if problem:
                raise ValueError(problem)
            parts = {}
            for info in pkg.infolist():
                data = _docx_part_bytes(pkg, info.filename)
                if info.filename.lower().endswith((".xml", ".rels")):
                    problem = _docx_entity_problem(data, info.filename)
                    if problem:
                        raise ValueError(problem)
                parts[info.filename] = data
            styles = parse_styles(pkg)
            sizes = media_pixel_sizes(pkg)
            doc_rels = part_rels(pkg, "word/document.xml")
            for name in sorted(pkg.namelist()):
                if re.match(r"word/(?:header|footer)[A-Za-z0-9_\-]*\.xml$", name):
                    aux[name] = (ooxml_part_text(pkg.read(name)),
                                 part_rels(pkg, name))
        xml_before = ooxml_part_text(parts["word/document.xml"])
    except (zipfile.BadZipFile, KeyError, ET.ParseError, UnicodeDecodeError, OSError,
            RuntimeError, NotImplementedError, ValueError, zlib.error, EOFError) as e:
        # A corrupt DEFLATE member raises zlib.error, not OSError (F25).
        return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                "error": f"unreadable DOCX package: {type(e).__name__}: {e}", "ok": False}
    referenced_aux = referenced_header_footer_parts(parts, xml_before)

    # 0. THE LOCAL ZOTERO REFRESH (and the style-store reconcile), so every
    # later rule -- and the delivered file -- sees the numbering a Word/Zotero
    # refresh would produce. A refusal (an unresolvable field, a bibliography
    # the rebuild cannot own) leaves the document untouched and is reported:
    # the flatten guard below then still refuses to freeze a stale numbering.
    zotero_refresh = {"changed": False, "skip": "disabled by policy"}
    if _policy_flag(policy, "refresh_zotero_fields", True):
        _zr = refresh_zotero_parts(parts, policy)
        zotero_refresh = {k: v for k, v in _zr.items() if k != "parts"}
        if _zr.get("changed"):
            parts = _zr["parts"]
            xml_before = ooxml_part_text(parts["word/document.xml"])
    # 0b. REFERENCE-ENTRY REPAIRS: the facts a sibling .bib supplies repair the
    # FMT-R1/R2/R3 shapes in the bibliography text; the Zotero library itself is
    # not written (a later refresh would restore the library's own values, and
    # the rules would report that again -- never a silent drift).
    reference_repair = {"changed": False, "repairs": [], "skipped": []}
    if _policy_flag(policy, "repair_reference_entries", True):
        bibs = sorted(p for p in Path(src).parent.glob("*.bib") if p.is_file())
        if bibs:
            _rr = repair_reference_entries(xml_before, load_bib_facts(bibs))
            reference_repair = {k: v for k, v in _rr.items() if k != "xml"}
            if _rr.get("changed"):
                xml_before = _rr["xml"]
    xml_after, changes, meta = fix_document(xml_before, styles, policy,
                                            sizes=sizes, rels=doc_rels)
    if zotero_refresh.get("changed"):
        changes = list(zotero_refresh.get("changes") or []) + list(changes)
    if reference_repair.get("changed"):
        changes = [f"reference-entry repair: {len(reference_repair['repairs'])} entr(y/ies) "
                   f"repaired from the package's own bibliography ("
                   + ", ".join(sorted({r['rule'] for r in reference_repair['repairs']})) + ")"
                   ] + list(changes)
    try:
        ET.fromstring(xml_after)
        xml_wellformed, xml_detail = True, ""
    except ET.ParseError as e:
        # The byte-level splices must never unbalance the document. `docx
        # validate` is optional, so the parse check is the always-on fence: a
        # malformed output must fail the fixer's own verification, not ship.
        xml_wellformed, xml_detail = False, str(e)
    # LIVE-FIELD FENCE: a mechanical fix must carry every Zotero field over
    # unchanged. The stray-empty-paragraph rule once deleted the no-text
    # paragraph holding a Zotero bibliography's closing fldChar end, leaving
    # the field unterminated; the gate below turns any such change into a
    # failed self-verification, so the caller keeps the original file.
    fields_before = zotero_field_report(xml_before)
    fields_after = zotero_field_report(xml_after)
    field_problems = zotero_field_continuity_problems(fields_before, fields_after)
    field_signature_kept = (zotero_field_signature(fields_before)
                            == zotero_field_signature(fields_after))
    if policy.get("unlink_zotero_fields"):
        # Explicit submission-copy policy: the fields are MEANT to become plain
        # text, so the continuity gate stands down for this one caller. It does
        # NOT stand down for a STALE document: the documented workflow is
        # "refresh, re-run zotero-check, and only then flatten", and flattening
        # a stale document freezes the wrong numbers in the submission copy (no
        # later refresh can repair a field that is no longer a field).
        field_parts = [(name, _ooxml_part_codec(parts[name])[0])
                       for name in sorted(parts)
                       if name in ZOTERO_FIELD_PARTS
                       or ZOTERO_FIELD_AUX_PARTS_RE.search(name)]
        stale = [r for r in zotero_parity_rows_for_parts(field_parts)
                 if r.get("rule") in ("FMT-Z1", "FMT-Z2", "FMT-Z4")]
        if stale:
            return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                    "error": (f"refusing to flatten a stale document: "
                              f"{len(stale)} stale-citation fault(s) (FMT-Z1/Z2/Z4) must be "
                              f"repaired in Word/Zotero and `zotero-check` re-run before "
                              f"`unlink_zotero_fields` unlinks the fields -- flattening now "
                              f"freezes the wrong numbering in the submission copy"),
                    "ok": False}
        field_errors = []
    else:
        field_errors = list(field_problems["errors"])
        if not field_signature_kept:
            field_errors.append("a mechanical fix changed which live fields exist (one was "
                                "added, removed or left unterminated); the formatter must carry "
                                "every field over unchanged")
    parts_new = dict(parts)
    # Re-encode each rewritten part in the FORM IT ARRIVED IN: a legal UTF-16
    # main part decoded by ooxml_part_text and then written as UTF-8 under its
    # own `encoding="UTF-16"` declaration is unreadable, while the string-based
    # verification (ET.fromstring on the str) still reported `xml_wellformed`.
    doc_encode = _ooxml_part_codec(parts["word/document.xml"])[1]
    parts_new["word/document.xml"] = doc_encode(xml_after)
    for name, (axml, arels) in aux.items():
        if name not in referenced_aux:
            # An orphan part is not printed and the scanner ignores it by design;
            # repairing it changed bytes the scan never judged.
            continue
        # The two repairs are applied in sequence against the SAME evolving
        # string. Each fix set's offsets are computed on the string it is
        # applied to; applying both to the original overwrote the first result
        # (a header needing both a geometry and a PAGE-field repair kept the
        # distorted image while the report claimed both were fixed).
        _arows, afixes = drawing_geometry_rows(axml, arels, sizes, src.name, policy)
        axml_fixed = apply_edits(axml, afixes) if afixes else axml
        # FMT-S10: a referenced footer/header part with two PAGE fields. The
        # normal `fix` path must repair it too, or the fixer's own verification
        # finds a remaining mechanical rule and rejects the output.
        _pf = page_field_fixes(axml_fixed)
        if _pf:
            axml_fixed = apply_edits(axml_fixed, _pf)
        if afixes or _pf:
            parts_new[name] = _ooxml_part_codec(parts.get(name, b""))[1](axml_fixed)
        if afixes:
            changes.append(f"restored the aspect ratio of {len(afixes)} embedded "
                           f"image extent(s) in {posixpath.basename(name)}")
        if _pf:
            changes.append(f"removed {len(_pf)} duplicate PAGE field paragraph(s) from "
                           f"{posixpath.basename(name)}")
    if policy.get("unlink_zotero_fields"):
        # `fix_document` sees only word/document.xml. A note-style manuscript
        # keeps its Zotero citations in footnotes/endnotes (and a header/footer
        # can carry a bibliography field): flatten every Zotero field part, not
        # just the body, or the command claims a field-free copy that is not.
        for _name in sorted(parts_new):
            if not (_name in ZOTERO_FIELD_PARTS
                    or ZOTERO_FIELD_AUX_PARTS_RE.search(_name)):
                continue
            _txt, _encode = _ooxml_part_codec(parts_new[_name])
            _new, _removed = _unlink_fields(_txt)
            if _removed:
                parts_new[_name] = _encode(_new)
                changes.append(f"unlinked {_removed} Zotero field(s) in "
                               f"{posixpath.basename(_name)}")
    # Write to a sibling temp and publish only after verification: a failed
    # write/verify must leave a pre-existing --out untouched (and never expose
    # a partial package at the requested path).
    tmp_out = out.with_name(f".{out.name}.tmp-{os.getpid()}-{os.urandom(4).hex()}")
    try:
        # `--out` may name a path in a directory that does not exist yet: the
        # report command's atomic writer creates it, but this staging ZIP was
        # opened first, so FileNotFoundError aborted the fix (F46).
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp_out, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in parts_new.items():
                z.writestr(name, data)
    except (OSError, RuntimeError, NotImplementedError) as e:
        try:
            tmp_out.unlink()
        except OSError:
            pass
        return {"source": str(src), "output": str(out), "changes": [], "verified": {},
                "error": f"could not write the fixed DOCX: {type(e).__name__}: {e}",
                "ok": False}

    # Text identity is about the DOCUMENT TEXT, not about paragraph count: a
    # fix may delete an empty paragraph or split a run, which changes the
    # newline count but not a single character of text. A caption the fixer
    # MERGED is the one structural change that joins two paragraph texts into
    # one; `fix_document` records the joined baseline, and the comparison uses
    # it so the merge is verified against the same text it started from.
    text_before = "\n".join(t for t in (text_of(p[2]) for p in paragraphs(xml_before)) if t.strip())
    text_after = "\n".join(t for t in (text_of(p[2]) for p in paragraphs(xml_after)) if t.strip())
    text_baseline = meta.get("text_baseline") or text_before
    quote_free = lambda s: re.sub(r"[\"'\u2018\u2019\u201c\u201d]", "", s)
    # The recorded text edits (citation journals, spelling, hyphenation) are the
    # only allowed text differences; rebuild the expected text by applying them to
    # the STAGE the edits were recorded against (descending offsets, so they stay
    # valid). `text_stage` differs from the input only by the structural fixes --
    # which delete empty paragraphs, never text -- and the quote normalisation.
    stage_xml = meta.get("text_stage_xml") or xml_before
    stage_paras = [text_of(p[2]) for p in paragraphs(stage_xml)]
    text_stage = "\n".join(t for t in stage_paras if t.strip())
    by_para = {}
    for idx, s, e, repl in meta.get("text_edits") or []:
        by_para.setdefault(idx, []).append((s, e, repl))
    expected_paras = _apply_recorded_text_edits(stage_paras, by_para)
    text_expected = "\n".join(t for t in expected_paras if t.strip())
    with zipfile.ZipFile(tmp_out) as pkg:
        same_parts = all(pkg.read(n) == d for n, d in parts_new.items())
        styles_after = parse_styles(pkg)
    before_rows = analyse_document(xml_before, styles, policy, src.name,
                                   sizes=sizes, rels=doc_rels)["rows"]
    after_rows = analyse_document(xml_after, styles_after, policy, src.name,
                                  sizes=sizes, rels=doc_rels)["rows"]
    # EVERY mechanical finding still present in the output, not just the rules
    # that happened to be present before the fix: the intersection hid a repair
    # that INTRODUCED a new mechanical defect, so the fixer self-verified clean
    # while the new rule survived.
    mech_after = {r["rule"] for r in after_rows if r["fix"] == "mechanical"}
    remaining = sorted(mech_after)
    # The body-only analyse_document() call above cannot see a header/footer
    # part. Re-read every REFERENCED aux part the fixer touched (orphan parts are
    # ignored by the scanner and must not fail the fence here). The AUX rules
    # derive `fix` from the CURRENT shape, so after a PARTIAL repair the
    # surviving row can be reclassified manual and the old `fix=="mechanical"`
    # filter dropped it: keep the same ROW (rule + location) when it was
    # mechanical BEFORE the fix and is still present after, unless that row was
    # already manual before (F025). Row identity matters: another row of the
    # same rule may legitimately be editorial (a refused caption merge beside a
    # repaired one) and must not fail the fence.
    aux_remaining = []
    for name, (_axml, arels) in aux.items():
        if name not in referenced_aux:
            continue
        fixed = _ooxml_part_codec(parts_new.get(name, _axml.encode("utf-8")))[0]
        _aux_before = (drawing_geometry_rows(_axml, arels, sizes, src.name, policy)[0]
                       + page_field_rows([(name, _axml)], src.name))
        _before_mech = {(r["rule"], r.get("_part") or r.get("location"))
                        for r in _aux_before if r.get("fix") == "mechanical"}
        _aux_after = (drawing_geometry_rows(fixed, arels, sizes, src.name, policy)[0]
                      + page_field_rows([(name, fixed)], src.name))
        aux_remaining += [r["rule"] for r in _aux_after
                          if r["rule"] in MECHANICAL_RULES
                          and (r.get("fix") == "mechanical"
                               or (r["rule"], r.get("_part") or r.get("location"))
                               in _before_mech)]
    remaining = sorted(set(remaining) | set(aux_remaining))
    schema = validate_package(tmp_out)
    verified = {
        "zip_readable": True,
        "parts_intact": same_parts,
        "text_identical": text_baseline == text_after,
        "text_diff_only_quotes": quote_free(text_baseline) == quote_free(text_after),
        "text_stage_diff_only_quotes": quote_free(text_baseline) == quote_free(text_stage),
        "text_diff_only_recorded_edits": text_after == text_expected,
        "text_edits": len(meta.get("text_edits") or []),
        "caption_joins": len(meta.get("caption_joins") or []),
        "mechanical_findings_before": len([r for r in before_rows if r["fix"] == "mechanical"]),
        "mechanical_findings_after": len([r for r in after_rows if r["fix"] == "mechanical"]),
        "remaining_mechanical_rules": remaining,
        "schema_ok": schema[0], "schema_detail": schema[1],
        "xml_wellformed": xml_wellformed, "xml_detail": xml_detail,
        "zotero_fields_before": dict(fields_before["counts"]),
        "zotero_fields_after": dict(fields_after["counts"]),
        "zotero_field_signature_kept": field_signature_kept,
        "zotero_field_problems": field_problems["errors"],
        "zotero_field_warnings": field_problems["warnings"],
        "zotero_field_deleted": field_problems["deleted"],
        "zotero_field_plain_text": field_problems["plain_text"],
    }
    text_ok = bool(verified["text_identical"] or verified["text_diff_only_quotes"]
                   or (verified["text_stage_diff_only_quotes"]
                       and verified["text_diff_only_recorded_edits"]))
    ok = bool(same_parts
              and text_ok
              and not remaining
              and xml_wellformed
              and schema[0] is not False
              and not field_errors)
    # `cmd_fix` prints `rep["error"]` when the output is refused; without one it
    # fell back to a generic "a verification check failed", so a live-field
    # refusal named no field at all (F026). State the check that failed.
    failure_reasons = []
    if not same_parts:
        failure_reasons.append("the package parts were not carried through unchanged")
    if not text_ok:
        failure_reasons.append("the document text changed beyond the recorded edits")
    if remaining:
        failure_reasons.append("mechanical finding(s) still present: "
                               + ", ".join(remaining))
    if not xml_wellformed:
        failure_reasons.append(f"the output is not well-formed XML: {xml_detail}")
    if schema[0] is False:
        failure_reasons.append(f"schema validation failed: {schema[1]}")
    if field_errors:
        failure_reasons.append("live-field check failed: " + "; ".join(field_errors))
    if ok:
        try:
            os.replace(tmp_out, out)
        except OSError as e:
            try:
                tmp_out.unlink()
            except OSError:
                pass
            return {"source": str(src), "output": str(out), "changes": changes,
                    "verified": verified,
                    "error": f"could not publish the fixed DOCX: {type(e).__name__}: {e}",
                    "ok": False}
    else:
        try:
            tmp_out.unlink()
        except OSError:
            pass
    result = {"source": str(src), "output": str(out), "changes": changes,
              "verified": verified, "zotero_refresh": zotero_refresh,
              "reference_repair": reference_repair, "ok": ok}
    if not ok:
        result["error"] = ("; ".join(failure_reasons)
                           or "a verification check failed")
    return result


def validate_package(path: Path):
    """(ok, detail) with the optional `docx` CLI; (None, reason) when unavailable."""
    exe = shutil.which("docx")
    if not exe:
        return None, "docx CLI not on PATH: schema check skipped"
    try:
        # The validator runs on an untrusted DOCX: its output must be capped
        # and its process group killed on timeout, like every other tool call
        # in this module (F59).
        rc, out, err = _run_text_tool([exe, "validate", str(path)], 300)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"docx validate could not run: {e}"
    lines = [ln for ln in (out or err).strip().splitlines() if ln.strip()]
    return rc == 0, (lines[-1] if lines else f"rc={rc}")


# A footer's page number: bare "2", "Page 2", "Page 2 of 10", "2/10" (F44).
_PAGE_NUMBER_RE = re.compile(r"(?:page\s*)?\d+(?:\s*(?:of|/)\s*\d+)?", re.I)


def blank_pages_in_text(text: str) -> dict:
    """Pages whose body is empty once running head/footer/page numbers are ignored."""
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages = pages[:-1]
    stripped = [[ln.strip() for ln in p.splitlines() if ln.strip()] for p in pages]
    n = len(stripped)
    freq = Counter(ln for page in stripped for ln in page)
    furniture = {ln for ln, c in freq.items() if n and c >= max(2, int(0.6 * n))}
    blank = [i for i, page in enumerate(stripped, 1)
             if not [ln for ln in page if ln not in furniture
                     and not _PAGE_NUMBER_RE.fullmatch(ln)]]
    return {"pages": n, "blank_pages": blank, "furniture": sorted(furniture)}


# ---- deliverable validation (DOCX XML + LaTeX) ----------------------------
# What the editing stages must run after every edit: a DOCX whose parts do not
# parse (or that fails the `docx` schema check) and a .tex that does not compile
# are broken deliverables, no matter how good the prose is.

# `-norc` stops latexmk reading a package/user latexmkrc (arbitrary Perl code
# execution from an agent-writable package; F14). The non-latexmk engines do
# not read an rc file.
LATEX_ENGINES = (("latexmk", ["latexmk", "-norc", "-pdf", "-interaction=nonstopmode",
                              "-halt-on-error"]),
                 ("xelatex", ["xelatex", "-interaction=nonstopmode", "-halt-on-error"]),
                 ("pdflatex", ["pdflatex", "-interaction=nonstopmode", "-halt-on-error"]),
                 ("lualatex", ["lualatex", "-interaction=nonstopmode", "-halt-on-error"]))


def latex_engine() -> tuple | None:
    """(name, argv) of the first available TeX engine, or None."""
    for name, argv in LATEX_ENGINES:
        exe = shutil.which(argv[0])
        if exe:
            return name, [exe] + argv[1:]
    return None


def validate_docx_parts(path: Path) -> dict:
    """Validate one DOCX: zip readable, every XML/rels part parses, optional schema."""
    errs = []
    try:
        with zipfile.ZipFile(path) as z:
            names = z.namelist()
            if "word/document.xml" not in names:
                errs.append("word/document.xml is missing from the package")
            problem = _docx_zip_problem(z)
            if problem:
                errs.append(f"the package is over the read budget: {problem}")
            for name in names:
                if not (name.endswith(".xml") or name.endswith(".rels")):
                    continue
                try:
                    ET.fromstring(_docx_xml_part_guarded(z, name))
                except ET.ParseError as e:
                    errs.append(f"{name}: malformed XML ({e})")
                except (OSError, RuntimeError, NotImplementedError, zlib.error,
                        EOFError) as e:  # noqa: PERF203
                    errs.append(f"{name}: unreadable ({e})")
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError, zlib.error,
            EOFError) as e:
        errs.append(f"not a readable .docx zip ({type(e).__name__}: {e})")
    schema_ok, schema_detail = validate_package(path)
    if schema_ok is False:
        errs.append(f"schema check failed: {schema_detail}")
    return {"file": str(path), "kind": "docx", "ok": not errs, "errors": errs,
            "schema_ok": schema_ok,
            "detail": (schema_detail if schema_ok is None
                       else ("valid" if schema_ok else
                             f"schema check failed: {schema_detail}"))}


# --------------------------------------------------------------------------
# Official venue templates: restyle a package into the journal's own DOCX
# --------------------------------------------------------------------------

_STYLE_REF_RE = re.compile(
    r'<w:(?P<tag>pStyle|rStyle)\b[^>]*?w:val\s*=\s*(?P<q>["\'])(?P<val>[^"\']+)(?P=q)')
# Direct properties the template's styles are supposed to own. Semantic run
# formatting (b/i/u/color/vertAlign/...) is deliberately NOT stripped.
_DIRECT_FORMAT_PATTERNS = (
    r"<w:spacing(?=[\s/>])[^>]*/>",
    r"<w:ind(?=[\s/>])[^>]*/>",
    r"<w:jc(?=[\s/>])[^>]*/>",
    r"<w:rFonts(?=[\s/>])[^>]*/>",
    r"<w:sz(?=[\s/>])[^>]*/>",
    r"<w:szCs(?=[\s/>])[^>]*/>",
)
# A tracked property change records the value BEFORE the edit. Its nested
# `w:pPr`/`w:rPr` is revision history, never live formatting, so the direct
# properties inside it must survive every template restyle.
_REVISION_RECORD_RE = re.compile(
    r"<w:(?P<tag>pPrChange|rPrChange|tblPrChange|trPrChange|tcPrChange|"
    r"sectPrChange|numberingChange)(?=[\s/>])[^>]*/>"
    r"|<w:(?P<open>pPrChange|rPrChange|tblPrChange|trPrChange|tcPrChange|"
    r"sectPrChange|numberingChange)(?=[\s>])[\s\S]*?</w:(?P=open)\s*>")
# The template side must read a section exactly like the manuscript side: a
# legal self-closing `<w:sectPr .../>` is an empty section, and a lazy match
# ended at the NESTED close of a `w:sectPrChange`, returning an unbalanced
# prefix whose obsolete geometry was then adopted.
_SECT_RE = SECT_READ_RE
_RELS_TAG_RE = re.compile(r"<(?:[A-Za-z_][\w.\-]*:)?Relationship\b[^>]*>")


def _rels_entries(xml: str) -> list:
    """[{id, type, target}] from a `.rels` part, in any attribute order.

    OOXML attributes are unordered; a `Target`-before-`Type` template must
    yield the same header/footer role map as the canonical order.
    """
    out = []
    # A commented-out relationship is not live, and a namespace-prefixed
    # `<pkg:Relationship>` is a legal OPC entry.
    for m in _RELS_TAG_RE.finditer(_mask_noncontent(xml or "")):
        tag = m.group(0)
        rid, typ, target = attr_of(tag, "Id"), attr_of(tag, "Type"), attr_of(tag, "Target")
        if rid is None or target is None:
            continue
        out.append({"id": rid, "type": (typ or "").rsplit("/", 1)[-1].lower(),
                    "target": target})
    return out

# Another publisher's block headings ("Lead contact", "Key resources", ...) are
# VENUE DATA, never pipeline knowledge: the calling venue profile passes its own
# `foreign_container_headings` list and this default is empty, so the formatter
# carries no journal's vocabulary and stays venue-agnostic.
_FOREIGN_CONTAINERS_DEFAULT = ()
_SIMPLE_PAGE_FOOTER = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
    '<w:fldSimple w:instr=" PAGE \\* Arabic "><w:r><w:t>1</w:t></w:r></w:fldSimple>'
    '</w:p></w:ftr>')


def _xml_attr_value(value) -> str:
    """One XML attribute value, escaped for splicing into `w:val="..."`.

    Style ids are read from untrusted XML: `ElementTree` hands them back
    UNESCAPED (`A&amp;B` -> `A&B`), and interpolating that raw turned a legal
    style id into malformed OOXML (`w:val="A"B"`). A caller may also hand in the
    still-escaped textual form seen in the source (`_para_style` returns the raw
    attribute text), so decode once first: both spellings produce one escaped
    attribute value, and neither is double-escaped.
    """
    return xml_escape(unesc(str(value or ""))).replace('"', "&quot;")


def _set_para_style(para: str, style: str) -> str:
    """Force `w:pStyle` on a paragraph fragment (insert or replace).

    The target is the SAME live pPr `ppr_of()` (and therefore the scorer)
    reads: a commented-out pPr is not it, and the span comes from the balanced
    reader so an identical commented element before the live one cannot be
    spliced by `str.find`.
    """
    style = _xml_attr_value(style)
    span = _property_element_span(para, "pPr")
    if span is None:
        # No pPr: `insert_into_ppr` owns the self-closing `<w:p .../>` expansion
        # (an empty paragraph): the old fallback inserted the pPr AFTER the `/>`,
        # making it a sibling of the paragraph and the part schema-invalid (F23).
        return insert_into_ppr(para, f'<w:pStyle w:val="{style}"/>')
    s, e = span
    block = para[s:e]
    if block.rstrip().endswith("/>"):
        head = block[:block.rfind("/>")].rstrip() + ">"
        return para[:s] + head + f'<w:pStyle w:val="{style}"/>' + "</w:pPr>" + para[e:]
    live = _child_element_span(block, "pStyle")
    if live is not None:
        # Replace the LIVE direct child only: a `w:pPrChange` history record can
        # carry its own `w:pStyle`, and `count=1` used to hit that first.
        at = s + live[0]
        return para[:at] + f'<w:pStyle w:val="{style}"/>' + para[s + live[1]:]
    om = _PARAGRAPH_PROPERTIES_OPEN_RE.match(block)
    at = s + (om.end() if om else len("<w:pPr>"))
    return para[:at] + f'<w:pStyle w:val="{style}"/>' + para[at:]


def _style_index(styles_xml: str) -> tuple:
    """({styleId: (type, normalized-name)}, {(type, name): styleId})."""
    try:
        root = ET.fromstring(styles_xml)
    except ET.ParseError:
        return {}, {}
    by_id, by_name = {}, {}
    for st in root.iter(W + "style"):
        sid = str(st.get(W + "styleId") or "")
        if not sid:
            continue
        typ = str(st.get(W + "type") or "paragraph")
        name_el = st.find(W + "name")
        name = (str(name_el.get(W + "val")) if name_el is not None
                and name_el.get(W + "val") else sid)
        key = re.sub(r"[^a-z0-9]+", "", name.lower())
        by_id[sid] = (typ, key)
        by_name.setdefault((typ, key), sid)
    return by_id, by_name



def _apply_live_segments(xml: str, edit) -> str:
    """Apply `edit` to the LIVE bytes of `xml` only.

    Revision records (`_REVISION_RECORD_RE`) and comments/PIs are history or
    dead markup; a style remap must not rewrite them (F45). The spans are
    length-preserving offsets into `xml`, so untouched bytes stay identical.
    """
    spans = []
    for pat in (_REVISION_RECORD_RE, _XML_MISC_SPAN_RE):
        spans.extend((m.start(), m.end()) for m in pat.finditer(xml or ""))
    spans.sort()
    merged = []
    for a, b in spans:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    out, pos = [], 0
    for a, b in merged:
        out.append(edit(xml[pos:a]))
        out.append(xml[a:b])
        pos = b
    out.append(edit(xml[pos:]))
    return "".join(out)


def _strip_direct_format(para: str) -> tuple:
    """(fragment, removed_count): drop direct props that defeat a template style.

    The `*PrChange` records are split out first: their nested property bag is
    the value BEFORE the edit, so rewriting it destroyed the tracked change's
    old-format record (and counted it as a live style fix). Only the live
    segments between records are stripped.
    """
    removed = 0

    def strip_live(text: str) -> str:
        nonlocal removed
        for pat in _DIRECT_FORMAT_PATTERNS:
            text, n = re.subn(pat, "", text)
            removed += n
        return text

    out, pos = [], 0
    for m in _REVISION_RECORD_RE.finditer(para):
        out.append(strip_live(para[pos:m.start()]))
        out.append(m.group(0))              # history: left byte-identical
        pos = m.end()
    out.append(strip_live(para[pos:]))
    return "".join(out), removed


def _remap_style_refs(xml: str, mapping: dict) -> tuple:
    """(xml, count): rewrite pStyle/rStyle ids through the manuscript->template map.

    Only LIVE references are remapped: a `w:pStyle` inside `w:pPrChange`/
    `w:rPrChange` is the id BEFORE the edit, and rewriting it destroyed the
    tracked change's history (F45). The captured attribute is XML-decoded
    before the lookup because the map keys are decoded style ids; the raw
    `Emph&amp;A` never matched `Emph&A` and the reference dangled (F46).
    """
    count = [0]

    def sub(m):
        old = unesc(m.group("val"))
        new = mapping.get(old)
        if not new or new == old:
            return m.group(0)
        count[0] += 1
        return (m.group(0)[:m.start("val") - m.start(0)]
                + _xml_attr_value(new)
                + m.group(0)[m.end("val") - m.start(0):])

    return _apply_live_segments(xml, lambda text: _STYLE_REF_RE.sub(sub, text)), count[0]


def _live_sect_pr(sect: str) -> str:
    """`sect` with every `w:sectPrChange` record blanked, length preserved.

    The tracked-change record carries the section properties BEFORE the edit in
    its own nested `<w:sectPr>`; that section is not attached to the document
    any more. Reading geometry or header/footer references from it adopted the
    old revision's values, and a spliced replacement rewrote the history while
    the live section kept no geometry. Blanking (rather than deleting) keeps
    every offset usable for the caller's splice.
    """
    return _SECT_CHANGE_RE.sub(lambda m: " " * len(m.group(0)), sect)


def _noncontent_runs(text: str) -> list:
    """(start, end, original) for every run `_mask_noncontent` blanks.

    The mask is length-preserving, so a caller may locate a live span in the
    masked copy and splice the ORIGINAL bytes. This helper recovers those
    original runs for a protected edit.
    """
    masked = _mask_noncontent(text)
    runs = []
    i, n = 0, len(text)
    while i < n:
        if masked[i] == text[i]:
            i += 1
            continue
        j = i
        while j < n and masked[j] != text[j]:
            j += 1
        runs.append((i, j, text[i:j]))
        i = j
    return runs


def _protect_noncontent(text: str) -> tuple:
    """(protected, runs): cover each masked span with a unique sentinel.

    A section splice must FIND its anchors in `_mask_noncontent` (a
    commented-out section is not the live one) but it must not REWRITE those
    spans: the header/footer substitution regexes would otherwise edit a
    reference inside a comment, and the splice would lose the comment or a
    tracked deletion. The sentinel is a NUL-delimited index that no XML tag or
    substitution can match; `_restore_noncontent` puts every original run back
    after the live edit.
    """
    runs = _noncontent_runs(text)
    if not runs:
        return text, []
    parts, pos = [], 0
    for idx, (start, end, _orig) in enumerate(runs):
        parts.append(text[pos:start])
        parts.append(f"\x00{idx}\x00")
        pos = end
    parts.append(text[pos:])
    return "".join(parts), [orig for _s, _e, orig in runs]


def _restore_noncontent(text: str, runs: list) -> str:
    """Put every span protected by `_protect_noncontent` back byte-for-byte."""
    for idx, orig in enumerate(runs):
        text = text.replace(f"\x00{idx}\x00", orig, 1)
    return text


def _adopt_page_geometry(doc_xml: str, template_doc_xml: str) -> tuple:
    """(xml, applied): give EVERY manuscript section the template's geometry.

    The template's own (single) sectPr is the SOURCE. Page 1 is governed by the
    FIRST `w:sectPr` in document order (see `first_section_props`) and a
    title-page break splits the body into sections, so writing only the LAST one
    left page 1 -- and every middle section -- in the author's geometry: the
    delivered package was not the journal's layout, while the conformance
    report, which read the same last section, showed no gap.
    """
    # A commented-out/retired template section is not live: the manuscript
    # side below already masks, and the template side must read the same way
    # or obsolete geometry from a comment is copied into the manuscript (F39).
    t_sects = list(_SECT_RE.finditer(_mask_noncontent(template_doc_xml or "")))
    # The MANUSCRIPT side reads the same way `first_section_props` reads it: a
    # legal self-closing `<w:sectPr .../>` is an empty section and must not be
    # skipped, or page 1 silently keeps the author's geometry while the report
    # (which reads the first section correctly) shows the template's.
    m_sects = list(SECT_READ_RE.finditer(_mask_noncontent(doc_xml)))
    if not t_sects or not m_sects:
        return doc_xml, False
    # CT_SectPr's child order; a replacement must keep the sequence valid even
    # when the manuscript carries elements between the geometry children
    # (lnNumType/pgNumType/...), which re-serializing from scratch would move.
    order = ("headerReference", "footerReference", "footnotePr", "endnotePr", "type",
             "pgSz", "pgMar", "paperSrc", "pgBorders", "lnNumType", "pgNumType", "cols",
             "formProt", "vAlign", "noEndnote", "titlePg", "textDirection", "bidi",
             "rtlGutter", "docGrid", "printerSettings", "sectPrChange")
    tpl_sect = _live_sect_pr(t_sects[-1].group(0))
    geo = {tag: elem(tpl_sect, tag) for tag in ("pgSz", "pgMar", "cols", "docGrid")}
    geo = {k: v for k, v in geo.items() if v}
    if not geo:
        return doc_xml, False

    def adopt(body: str) -> str:
        if body.rstrip().endswith("/>"):
            # Expand the empty section first: the geometry children belong
            # INSIDE it, and a splice before the tag's `/>` would orphan them.
            body = body[:body.rfind("/>")].rstrip() + ">" + "</w:sectPr>"
        # Every lookup/splice below is against the LIVE section only: the
        # nested `w:sectPr` of a `w:sectPrChange` is revision history (F195).
        masked = _mask_noncontent(_live_sect_pr(body))
        for tag in ("pgSz", "pgMar", "cols", "docGrid"):
            el = elem(masked, tag)
            new_el = geo.get(tag)
            if el and new_el:
                at = masked.find(el)
                if at >= 0:
                    body = body[:at] + new_el + body[at + len(el):]
                    masked = masked[:at] + new_el + masked[at + len(el):]
            elif new_el:
                # The close may carry whitespace (`</w:sectPr >`, legal XML);
                # an exact-tag rfind returned -1 and spliced the new child at
                # the end of the section's bytes, corrupting the XML.
                close = None
                for close in re.finditer(r"</w:sectPr\s*>", masked):
                    pass
                if close is None:
                    return body
                pos = close.start()
                # `w:sectPrChange` is the LAST child in schema order, so a
                # missing geometry element must land BEFORE it, never after
                # (the masked scan cannot see the record's own tag).
                change = _SECT_CHANGE_RE.search(body)
                if change is not None:
                    pos = min(pos, change.start())
                idx = order.index(tag)
                for m in re.finditer(r"<w:([A-Za-z]+)(?=[\s/>])", masked):
                    name = m.group(1)
                    if name in order and order.index(name) > idx:
                        pos = min(pos, m.start())
                        break
                body = body[:pos] + new_el + body[pos:]
                masked = masked[:pos] + new_el + masked[pos:]
        return body

    for m in reversed(m_sects):                     # backwards: offsets stay valid
        body, runs = _protect_noncontent(doc_xml[m.start():m.end()])
        doc_xml = (doc_xml[:m.start()] + _restore_noncontent(adopt(body), runs)
                   + doc_xml[m.end():])
    return doc_xml, True


def _ct_has_partname(ct: str, partname: str) -> bool:
    """Whether the content-types part already declares `partname` (decoded)."""
    for m in re.finditer(r"<Override(?=[\s/>])[^>]*>", ct or ""):
        if attr_of(m.group(0), "PartName") == partname:
            return True
    return False


def _template_front_parts(tpkg: zipfile.ZipFile, parts: dict, tnames: set) -> dict:
    """Copy the template's whole header/footer role map into the package.

    Every role the template defines -- first, default (odd) and EVEN -- is
    carried, together with the `w:evenAndOddHeaders` parity setting the
    template relies on: a template whose furniture alternates by page parity
    (Frontiers: the page number on odd pages and its typeset-provisional note on
    even ones; a running head defined for even pages only) loses half of its
    furniture when only first+default are copied.

    The FIRST-page footer is always a plain synthetic PAGE field, and an EVEN
    footer that is not plain pagination -- a VML/DrawingML text box, or a part
    carrying the template's own typesetting prose ("This is a provisional
    file...") -- is replaced by the same plain footer. Word refuses a template
    text-box footer re-roled to first/even ("the file appears to be corrupted"
    on open), and the pipeline takes STRUCTURE from a template, never its
    prose. Every substitution is reported in `footer_replaced`.
    """
    try:
        tdoc = ooxml_part_text(_docx_part_bytes(tpkg, "word/document.xml"))
        trels = (ooxml_part_text(_docx_part_bytes(tpkg, "word/_rels/document.xml.rels"))
                 if "word/_rels/document.xml.rels" in tnames else "")
        tset = (ooxml_part_text(_docx_part_bytes(tpkg, "word/settings.xml"))
                if "word/settings.xml" in tnames else "")
    except (KeyError, OSError, RuntimeError, NotImplementedError,
            zlib.error, EOFError):
        return {}
    rel_map = {e["id"]: (e["type"], e["target"]) for e in _rels_entries(trels)}
    refs = {"header": {}, "footer": {}}
    # A headerReference inside a commented-out/retired template section is not
    # a live role: harvesting raw bytes copied a dead part into the manuscript
    # (F54). Masking is length-preserving, so the tags read the same.
    tdoc_live = _mask_noncontent(tdoc)
    sect = _SECT_RE.findall(tdoc_live)
    ref_re = re.compile(r"<w:(header|footer)Reference\b[^>]*>")

    def harvest(xml: str, roles: tuple) -> None:
        # Word writes `w:type` before or after `r:id` depending on the
        # producer; an order-sensitive pattern silently copied no furniture.
        for m in ref_re.finditer(xml):
            # Attribute values may carry either quote character; a
            # double-quote-only reader treated a legal single-quoted template
            # as having no furniture at all.
            tag = m.group(0)
            rtype = attr_of(tag, "w:type") or attr_of(tag, "type") or ""
            rid = attr_of(tag, "r:id") or attr_of(tag, "id") or ""
            if rtype in roles and rtype not in refs[m.group(1)] and rid:
                refs[m.group(1)][rtype] = rid

    # Page 1 is governed by the FIRST section (`_apply_front_refs` writes the
    # "first" role there), while the running head/footer belong to the
    # template's body section. Reading every role from sect[-1] copied the
    # running head into the first-page role -- the logo header of a template
    # that splits its title page off was left behind while the change log
    # still claimed it had been copied.
    for role, order in (("first", sect),
                        ("default", list(reversed(sect))),
                        ("even", list(reversed(sect)))):
        for one in order:
            harvest(one, (role,))
    if not (refs["header"] or refs["footer"]):
        return {}
    copied, issued = [], {}

    def copy_part(src_name: str, dest_name: str) -> bool:
        full = f"word/{src_name}"
        if full not in tnames:
            return False
        parts[f"word/{dest_name}"] = _docx_part_bytes(tpkg, full)
        copied.append(dest_name)
        rels_name = f"word/_rels/{src_name}.rels"
        if rels_name in tnames:
            rxml, rxml_encode = _ooxml_part_codec(_docx_part_bytes(tpkg, rels_name))
            for rm in _rels_entries(rxml):
                if rm["type"] != "image":
                    continue
                # The relationship target is RELATIVE TO THE HEADER/FOOTER PART
                # (`word/`), so the rewritten target must keep the media
                # directory: `media/logo.png` -> `media/venue_logo.png`, never a
                # bare `venue_logo.png` (which resolves to word/venue_logo.png,
                # a missing part -- the logo then renders as an empty frame).
                media = rm["target"]
                # A package-absolute target (`/word/media/logo.png`) is
                # resolved from the package root, not from `word/`: joining
                # discarded `word/` and the image was never copied (F56).
                if media.startswith("/"):
                    src_media = posixpath.normpath(media.lstrip("/"))
                else:
                    src_media = posixpath.normpath(posixpath.join("word", media))
                if not src_media.startswith("word/") or ".." in Path(src_media).parts:
                    continue
                dest_media = posixpath.join(posixpath.dirname(src_media),
                                            f"venue_{posixpath.basename(media)}")
                if dest_media not in parts and src_media in tnames:
                    parts[dest_media] = _docx_part_bytes(tpkg, src_media)
                rel_target = posixpath.relpath(dest_media, "word")
                # The relationship may use either quote character: a
                # double-quote-only replace left the copied part pointing at the
                # OLD target (a part that was not copied), so the logo vanished.
                rxml = re.sub(
                    r"(Target\s*=\s*)([\"'])" + re.escape(media) + r"\2",
                    lambda mm: mm.group(1) + mm.group(2) + rel_target + mm.group(2),
                    rxml)
            parts[f"word/_rels/{dest_name}.rels"] = rxml_encode(rxml)
        hdr = ooxml_part_text(_docx_part_bytes(tpkg, full))
        issued[dest_name] = bool(re.search(r"<w:drawing|<w:pict|<v:imagedata|<a:blip", hdr))
        return True

    def target_of(kind: str, role: str) -> str:
        rid = refs[kind].get(role)
        k, target = rel_map.get(rid, ("", "")) if rid else ("", "")
        if k != kind or not target:
            return ""
        # A Target may be package-absolute (`/word/header1.xml`). It is
        # relative to `word/` here, so strip the leading slash (and a leading
        # `word/`) before checking the template's parts.
        norm = target.lstrip("/").replace("\\", "/")
        rel = norm[len("word/"):] if norm.startswith("word/") else norm
        return rel if f"word/{rel}" in tnames else ""

    by_target = {}

    def carry(kind: str, role: str, dest: str) -> str:
        """Copy the template part for one role (deduped by source part)."""
        target = target_of(kind, role)
        if not target:
            return ""
        if target in by_target:
            return by_target[target]
        if copy_part(target, dest):
            by_target[target] = dest
            return dest
        return ""

    def synthesize(dest: str) -> str:
        parts[f"word/{dest}"] = _SIMPLE_PAGE_FOOTER.encode("utf-8")
        copied.append(dest)
        issued[dest] = False
        return dest

    def footer_part_is_plain_pagination(role: str) -> bool:
        """Pagination only: a PAGE field, no text box and no visible prose.

        Word accepts the template's AlternateContent (VML/DrawingML text-box)
        footer as the DEFAULT footer, but refuses the very same part in the
        first/even roles ("the file appears to be corrupted" on open), and a
        role-tagged part is what the schema asks for -- so only plain
        pagination parts are re-roled.
        """
        target = target_of("footer", role)
        if not target:
            return False
        xml = ooxml_part_text(_docx_part_bytes(tpkg, f"word/{target}"))
        has_page = bool(re.search(r"<w:instrText[^>]*>[^<]*\bPAGE\b", xml, re.I))
        if not has_page:
            # `w:instr` may be either quote character; a double-quote-only
            # pattern read a legal single-quoted field as "no PAGE field".
            for m in re.finditer(r"<w:fldSimple(?=[\s/>])[^>]*>", xml):
                if re.search(r"\bPAGE\b", attr_of(m.group(0), "w:instr") or "", re.I):
                    has_page = True
                    break
        if not has_page:
            return False
        if re.search(r"<w:txbxContent|<wps:wsp|<w:pict\b", xml):
            return False
        # `text_of` reads every legal `w:t` close (`</w:t >`, attributes in any
        # order) and decodes entities. The private exact-close regex saw an
        # empty string for a prose footer ending `</w:t >`, so the template's
        # own "Typeset by ..." note was classified as plain pagination.
        visible = text_of(xml)
        return not re.search(r"[A-Za-z]", visible)

    out = {"footer_replaced": []}
    for role, dest in (("first", "header_venue_first.xml"),
                       ("default", "header_venue_default.xml"),
                       ("even", "header_venue_even.xml")):
        # A template with a single header uses it on every page, first included.
        part = carry("header", role, dest) if role != "first" \
            else (carry("header", "first", dest) or carry("header", "default", dest))
        if part:
            out[f"header_{role}"] = part
    for role, dest in (("first", "footer_venue_first.xml"),
                       ("default", "footer_venue_default.xml"),
                       ("even", "footer_venue_even.xml")):
        target = target_of("footer", role)
        # first: always the plain synthetic page number (a re-roled template
        # text box corrupts the file); even: only plain pagination (the
        # template's typeset-provisional prose must not reach the manuscript);
        # default: the template's own part, as before.
        if not target or role == "first":
            keep = False
        elif role == "even":
            keep = footer_part_is_plain_pagination(role)
        else:
            keep = True
        part = carry("footer", role, dest) if keep else ""
        if not keep and target:
            out["footer_replaced"].append(role)
        if not part and (role == "first" or target):
            # pagination the manuscript must have; first page included
            part = synthesize(dest)
        if part:
            out[f"footer_{role}"] = part
    out["even_odd"] = (is_on(tset, "evenAndOddHeaders")
                       or any(k.startswith(("header_even", "footer_even")) for k in out))
    out["logo"] = bool(issued.get(out.get("header_first", ""), False))
    out["copied"] = copied
    # content-type overrides for the new parts + media defaults
    ct, ct_encode = _ooxml_part_codec(parts.get("[Content_Types].xml", b""))
    for name in copied:
        kind = "header" if name.startswith("header") else "footer"
        if not _ct_has_partname(ct, f"/word/{name}"):
            ct = ct.replace("</Types>",
                            f'<Override PartName="/word/{name}" ContentType="application/vnd.'
                            f'openxmlformats-officedocument.wordprocessingml.{kind}+xml"/>'
                            f'</Types>')
    for media in [n for n in parts if n.startswith("word/media/venue_")]:
        ext = Path(media).suffix.lstrip(".").lower()
        ctype = {"jpeg": "image/jpeg", "jpg": "image/jpeg", "png": "image/png",
                 "gif": "image/gif", "emf": "image/x-emf", "wmf": "image/x-wmf"}.get(ext)
        if ctype and f'Extension="{ext}"' not in ct:
            ct = ct.replace("</Types>", f'<Default Extension="{ext}" ContentType="{ctype}"/>'
                                       f'</Types>')
    parts["[Content_Types].xml"] = ct_encode(ct)
    # document relationships (fresh ids)
    rels, rels_encode = _ooxml_part_codec(
        parts.get("word/_rels/document.xml.rels", b""))
    used = set(re.findall(r"\bId\s*=\s*[\"']([^\"']+)[\"']", rels))
    n = 2001
    for key, dest in (("header_default", out.get("header_default")),
                      ("header_first", out.get("header_first")),
                      ("header_even", out.get("header_even")),
                      ("footer_default", out.get("footer_default")),
                      ("footer_first", out.get("footer_first")),
                      ("footer_even", out.get("footer_even"))):
        if not dest:
            continue
        while f"rId{n}" in used:
            n += 1
        rid = f"rId{n}"
        used.add(rid)
        n += 1
        kind = "header" if key.startswith("header") else "footer"
        # A legal `</Relationships >` must still be a splice point; the exact
        # spelling produced no relationship while the r:id was still written
        # (F012). Only record the id when the entry actually landed.
        mclose = re.search(r"</Relationships\s*>", rels)
        if mclose is None:
            continue
        rels = (rels[:mclose.start()]
                + f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/'
                  f'officeDocument/2006/relationships/{kind}" Target="{dest}"/>'
                + rels[mclose.start():])
        if not re.search(r"\bId\s*=\s*[\"']" + re.escape(rid) + r"[\"']", rels):
            continue
        out[key + "_rid"] = rid
    parts["word/_rels/document.xml.rels"] = rels_encode(rels)
    return out


def template_style_roles(template: Path) -> dict:
    """The style ids a TEMPLATE uses for its front matter and heading levels.

    Venue-agnostic: the roles are read from the template's own styles.xml
    (`title`, `author list`/`authors`, the styles whose aliases cover both
    keywords and abstract, `heading 1..5`, `caption`), and the deepest heading
    level the template's own document actually uses becomes the level cap -- a
    template that never nests sub-sub-sections does not get them imposed on
    the manuscript. The template document's own first-paragraph style also
    supplies the title/front style (e.g. the supplementary template's
    SupplementaryMaterial), so a supplementary document is not stamped with
    the manuscript Title style (F03/F05).
    """
    try:
        with zipfile.ZipFile(template) as tpkg:
            problem = _docx_zip_problem(tpkg)
            if problem:
                raise OSError(problem)
            styles = ooxml_part_text(_docx_xml_part_guarded(tpkg, "word/styles.xml"))
            doc = ooxml_part_text(_docx_xml_part_guarded(tpkg, "word/document.xml"))
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError,
            NotImplementedError, zlib.error, EOFError):
        return {}
    roles = {"headings": {}}
    style_keys_by_id = {}
    try:
        root = ET.fromstring(styles)
    except ET.ParseError:
        return {}
    for st in root.iter(W + "style"):
        sid = str(st.get(W + "styleId") or "")
        if not sid:
            continue
        name_el = st.find(W + "name")
        name = str(name_el.get(W + "val")) if name_el is not None else sid
        keys = {re.sub(r"[^a-z0-9]+", "", name.lower())}
        aliases_el = st.find(W + "aliases")
        if aliases_el is not None and aliases_el.get(W + "val"):
            keys |= {re.sub(r"[^a-z0-9]+", "", a.lower())
                     for a in str(aliases_el.get(W + "val")).split(",")}
        style_keys_by_id[sid] = set(keys)
        if "title" in keys and "title" not in roles:
            roles["title"] = sid
        if keys & {"authorlist", "authors", "author"} and "author" not in roles:
            roles["author"] = sid
        if "keywords" in keys and "abstract" in keys and "author" not in roles:
            roles["author"] = sid          # the front-matter style by its aliases
        for level in range(1, 6):
            if f"heading{level}" in keys:
                roles["headings"].setdefault(level, sid)
        if "caption" in keys and "caption" not in roles:
            roles["caption"] = sid
    used = {}
    # Read the tag's own `w:val` through `attr_of`: the double-quote-only
    # pattern also required `w:val` to be the first attribute, so a legal
    # `w:pStyle w:val='Heading1'` made the depth fall back to 2.
    for m in re.finditer(r"<w:pStyle(?=[\s/>])[^>]*>", _mask_noncontent(doc)):
        sid = attr_of(m.group(0), "w:val")
        if sid:
            used[sid] = used.get(sid, 0) + 1
    # The template document's own first non-empty paragraph style is the
    # template's front-title style (Title for the manuscript template,
    # SupplementaryMaterial for the supplementary one). Only fall back to the
    # style NAME when that paragraph carries no (or a heading) style.
    first_tpl_sid = ""
    for _p0, _p1, _frag in paragraphs(doc):
        if text_of(_frag).strip():
            first_tpl_sid = _para_style_id(_frag)
            break
    if (first_tpl_sid and first_tpl_sid in used
            and first_tpl_sid not in (roles.get("headings") or {}).values()
            and first_tpl_sid != roles.get("author")):
        roles["title"] = first_tpl_sid
        _fk = style_keys_by_id.get(first_tpl_sid, set())
        roles["custom_first_style"] = not bool(_fk & {"title", "articletitle"})
    else:
        roles["custom_first_style"] = False
    depth = 0
    for level, sid in roles["headings"].items():
        # A heading style the template's own body uses ONCE is still part of
        # its hierarchy (the supplementary template's Heading2 appears once);
        # requiring two uses demoted conforming headings to Heading 1 (F03).
        if used.get(sid, 0) >= 1:
            depth = max(depth, level)
    roles["max_heading_level"] = depth or 2
    return roles


_HEADING_MAX_CHARS = 90
_HEADING_MAX_WORDS = 12
_HEADING_SKIP_PREFIXES = ("figure ", "fig. ", "fig ", "table ", "supplementary figure",
                          "supplementary table", "extended data ", "box ")


def _run_sizes(run: str) -> list:
    """Every live `w:sz` value in a run, quote-style independent.

    XML attribute quoting is not significant, so `w:val='20'` is the same size
    as `w:val="20"`; reading only the double-quoted spelling made a legal body
    run invisible to the dominant-size calculation.
    """
    out = []
    # `w:rPrChange` is the run's formatting BEFORE the tracked edit and a
    # comment is not markup: neither is the live size (F41).
    live = _mask_noncontent(live_rpr(run or ""))
    for tag in re.findall(r"<w:sz(?=[\s/>])[^>]*/?>", live):
        val = attr_of(tag, "w:val")
        digits = str(val).strip() if val is not None else ""
        # Bound the digit count before int(): a 5000-digit `w:val` passes
        # isdigit and raises ValueError beyond CPython's conversion limit,
        # aborting the template restyle instead of ignoring a nonsense size.
        if digits.isascii() and digits.isdecimal() and len(digits) <= 18:
            out.append(int(digits))
    return out


def _run_is_bold(run: str) -> bool:
    """True when the run carries a live direct `w:b` that is ON.

    Accepts both legal quote styles and the boolean spellings; a single-quoted
    `<w:b w:val='1'/>` is bold exactly like `<w:b/>`.
    """
    for tag in re.findall(r"<w:b(?=[\s/>])[^>]*/?>",
                          _mask_noncontent(live_rpr(run or ""))):
        val = attr_of(tag, "w:val")
        if val is None or str(val).strip().lower() in ("1", "true", "on"):
            return True
    return False


def _body_run_size(doc_xml: str):
    """The document's dominant run size (its body-text size), or None.

    Weighted by TEXT, over the long paragraphs that actually carry the prose: a
    short document's figure legends, tables and captions can outnumber its body
    runs, and their small sizes must not become the body baseline (that would
    turn every bold line above them into a "heading").
    """
    weights = Counter()
    for _p0, _p1, frag in paragraphs(doc_xml):
        if len(text_of(frag).split()) < 25:
            continue
        # `runs()` skips comments and the unrendered Fallback branch, and
        # `_run_sizes()` ignores `w:rPrChange`: dead runs must not shift the
        # body size that drives heading detection (F57).
        for _r0, _r1, run in runs(frag):
            t = text_of(run)
            for s in _run_sizes(run):
                weights[s] += len(t)
    if weights:
        return weights.most_common(1)[0][0]
    sizes = Counter(_run_sizes(doc_xml))
    if not sizes:
        return None
    return int(sizes.most_common(1)[0][0])


def heading_like_paragraphs(doc_xml: str, containers=()) -> list:
    """[(paragraph index, text, size)] of DIRECTLY-formatted section headings.

    A manuscript written in Word often carries its section headings as direct
    formatting -- a short bold line one or two points larger than the body text,
    with NO paragraph style at all. The template's Heading 1..N styles cannot
    apply to such a paragraph until it is tagged, and the normalizer's own
    direct-format strip (which exists so the template's typography shows) would
    otherwise flatten the heading into body text. Pure detection: the retag pass
    and the conformance report read the same rows.

    Deliberately conservative: only unstyled/Normal paragraphs whose every
    non-empty run is bold, whose size is at least 1 pt above the document's
    dominant run size, whose text is a short single line without a terminal
    period/comma/semicolon, and that are not captions, lists, table cells, front
    matter or a known foreign-publisher container heading.
    """
    body = _body_run_size(doc_xml)
    if body is None:
        return []
    paras = list(paragraphs(doc_xml))
    # `_table_spans` balances nested tables; the lazy regex this used to run
    # stopped at the inner `</w:tbl>`, so a paragraph of the OUTER table after a
    # nested one was read as body text and `_retag_headings` could stamp a
    # Heading style onto a short bold line inside a table cell.
    tables = _table_spans(doc_xml)
    entries = [i for i, p in enumerate(paras) if text_of(p[2]).strip()]
    skip = set(entries[:1])                       # the article title
    for i in entries[1:4]:                        # the author line
        t = text_of(paras[i][2]).strip()
        if len(t) < 400 and "@" not in t and ("," in t or " and " in t):
            skip.add(i)
            break
    for i in entries:                             # abstract / keywords front matter
        low = text_of(paras[i][2]).strip().lower()
        if low == "abstract" or low.startswith("keywords"):
            skip.add(i)
    out = []
    for i, (p0, p1, frag) in enumerate(paras):
        if i in skip or any(a <= p0 < b for a, b in tables):
            continue
        text = text_of(frag).strip()
        if not text or len(text) > _HEADING_MAX_CHARS \
                or len(text.split()) > _HEADING_MAX_WORDS:
            continue
        if not text[0].isalpha() or text[-1] in ".,;":
            continue
        low = text.lower()
        if low.startswith(_HEADING_SKIP_PREFIXES) \
                or low in {c.lower() for c in (containers or _FOREIGN_CONTAINERS_DEFAULT)}:
            continue
        pstyle = para_style(frag)
        if pstyle and pstyle != "Normal":
            continue
        if "<w:numPr" in frag:
            continue
        sizes, all_bold, has_text = [], True, False
        for run in re.findall(r"<w:r\b[\s\S]*?</w:r\s*>", frag):
            if not "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t\s*>", run)).strip():
                continue
            has_text = True
            if not _run_is_bold(run):
                all_bold = False
                break
            sizes += _run_sizes(run)
        if not (has_text and all_bold and sizes) or max(sizes) < body + 2:
            continue
        out.append((i, text, max(sizes)))
    return out


def _retag_headings(doc_xml: str, roles: dict, containers=()) -> tuple:
    """(xml, retagged): tag directly-formatted headings with the template's styles.

    The paragraph STYLE IS the only thing changed -- the text stays byte-identical,
    and the normalizer's direct-format strip that follows removes the local
    font/size/spacing so the template's Heading 1..N own the typography (and its
    automatic numbering comes along). The largest heading size becomes level 1,
    the next level 2, and so on, capped at the depth the template's own document
    uses. Every retag is reported so a review session can correct a mis-tag.
    """
    headings = dict(roles.get("headings") or {})
    if not headings:
        return doc_xml, []
    cands = heading_like_paragraphs(doc_xml, containers)
    if not cands:
        return doc_xml, []
    depth = max(1, int(roles.get("max_heading_level") or 2))
    level_of = {size: min(i + 1, depth)
                for i, size in enumerate(sorted({s for _i, _t, s in cands}, reverse=True))}
    paras = list(paragraphs(doc_xml))
    edits, done = [], []
    for i, text, size in cands:
        style = headings.get(level_of[size]) or headings.get(depth)
        if not style:
            continue
        p0, p1, frag = paras[i]
        edits.append((p0, p1, _set_para_style(frag, style)))
        done.append({"text": text[:80], "level": level_of[size], "style": style})
    return (apply_edits(doc_xml, edits) if edits else doc_xml), done


_CORRESP_RE = re.compile(r"^\s*\*\s*Correspondence\s*:", re.I)


def _ppr_extra(ppr_xml: str) -> str:
    """A template paragraph's NON-style pPr children (spacing/ind/jc/rPr)."""
    if not ppr_xml:
        return ""
    keep = []
    # CT_PPrBase order, not the order the template happens to serialize: the
    # children are spliced into a target pPr as one string, and spacing/jc
    # before keepNext/keepLines produced a schema-invalid bag. rPr is last.
    for tag in ("keepNext", "keepLines", "spacing", "ind", "jc", "rPr"):
        keep += re.findall(rf"<w:{tag}(?=[\s/>])[^>]*/>|<w:{tag}(?=[\s>])[^>]*>[\s\S]*?</w:{tag}\s*>",
                           ppr_xml)
    return "".join(keep)


def _template_front_layout(tpl_doc: str, roles: dict = None) -> dict:
    """The TEMPLATE's own paragraph properties for the first-page block.

    The title/author/keywords/abstract roles come from style ids, but a Word
    template formats its affiliation lines and its correspondence block with
    DIRECT `w:spacing` (before=240/after=0) and a Times New Roman cs font. The
    normalizer strips direct paragraph properties, so unless those values are
    copied from the template the block ends up under Normal's spacing -- which is
    exactly the "line spacing between the affiliation/correspondence lines is
    wrong" deviation. Returns {role: pPr-snippet} for affiliation (first and
    rest), correspondence, keywords, abstract_head and abstract_body.

    The front-matter style ids are the template's OWN (`roles`): comparing the
    literal `AuthorList`/`Heading1`/`Heading2` ids missed a template whose
    resolved ids differ, so its layout was never harvested.
    """
    legacy = roles is None
    roles = roles or {}
    if legacy:
        # A caller that resolved no roles (the pre-pass report) keeps the ids
        # this function historically keyed on.
        front_ids, heading_ids = {"AuthorList"}, {"Heading1", "Heading2"}
    else:
        front_ids = {sid for sid in (roles.get("author"),) if sid}
        heading_ids = {sid for sid in (roles.get("headings") or {}).values() if sid}
    out = {}
    paras = list(paragraphs(tpl_doc))
    affil = 0
    abstract_seen = False
    for _p0, _p1, frag in paras:
        text = text_of(frag).strip()
        ppr = ppr_of(frag)
        extra = _ppr_extra(ppr)
        if not text:
            continue
        style = ppr_style(ppr)
        if _CORRESP_RE.match(text):
            out.setdefault("correspondence", extra)
        elif style in front_ids and text.lower().startswith("keywords"):
            out.setdefault("keywords", extra)
        elif style in front_ids and text.lower() == "abstract":
            out.setdefault("abstract_head", extra)
            abstract_seen = True
        elif abstract_seen and "abstract_body" not in out and style not in heading_ids:
            out["abstract_body"] = extra
        elif re.match(r"^\d+[A-Z]", text) and "correspondence" not in text.lower():
            affil += 1
            out.setdefault("affiliation_first" if affil == 1 else "affiliation_rest", extra)
    return out


def _correspondence_lead(para_xml: str) -> int:
    """Leading spaces/tabs of the FIRST text-bearing correspondence run.

    `_CORRESP_RE` is matched against the paragraph's STRIPPED text, while the run
    walk starts at the unstripped paragraph: leading spaces therefore consumed
    the start of the label window ("  * Correspondence: Zhen Xie" bolded
    "  * Correspondenc" and left "e: ..." roman). Only the first text-bearing
    run's own leading whitespace extends that window -- a whitespace-only run
    before it is skipped by the walk itself, so counting its characters here
    would shift the bold span into the name.
    """
    for rm in re.finditer(r"<w:r\b[\s\S]*?</w:r\s*>", para_xml):
        tm = re.search(r"<w:t[^>]*>([\s\S]*?)</w:t\s*>", rm.group(0))
        if not tm:
            continue
        text = unesc(tm.group(1))
        if text.strip():
            return len(text) - len(text.lstrip(" \t"))
    return 0


def _bold_label_runs(para_xml: str) -> str:
    """Make the leading `* Correspondence:` label BOLD (template's own look).

    The label is often one run that also carries the name/email; the run is split
    at the colon so only the label is bold -- the concatenated w:t text stays
    byte-identical.
    """
    RPR_RE = re.compile(r"<w:rPr(?=[\s/>])(?:[^>]*/>|[^>]*>[\s\S]*?</w:rPr\s*>)")

    raw_text = text_of(para_xml)
    m = _CORRESP_RE.match(raw_text.strip())
    if not m:
        return para_xml
    left = len(m.group(0)) + _correspondence_lead(para_xml)
    out = para_xml
    for rm in list(re.finditer(r"<w:r\b[\s\S]*?</w:r\s*>", out)):
        run = rm.group(0)
        tm = re.search(r"(<w:t[^>]*>)([\s\S]*?)(</w:t\s*>)", run)
        if not tm:
            continue
        # `unesc`, not `xml.sax.saxutils.unescape`: the sax decoder only knows
        # `&amp;`/`&lt;`/`&gt;`, so a run carrying a numeric reference
        # (`&#8211;`, Word's own serialization for a dash) was under-decoded and
        # then re-escaped by with_text into `&amp;#8211;` -- visible junk in the
        # correspondence line. The text-identity check could not see it either
        # (both sides decode back to the same character through unesc), and the
        # bold/roman split point drifted because `left` counts decoded
        # characters while the under-decoded text is longer.
        text = unesc(tm.group(2))
        if not text.strip():
            continue
        take = min(left, len(text))
        head, tail = text[:take], text[take:]
        left -= take
        rpr = RPR_RE.search(run)
        props = rpr.group(0) if rpr else ""
        # ANY live direct w:b is the property, whatever its val: an explicit
        # `<w:b w:val="0"/>` is a live "not bold", not a missing property. The
        # old test recognized only <w:b/> and val 1/true/on, so it prepended a
        # second <w:b/> and left two live b children (schema-invalid: maxOccurs
        # is 1). Set the existing child on in place instead.
        bspan = _child_element_span(props, "b") if props else None
        if bspan is not None:
            bold = props[:bspan[0]] + "<w:b/>" + props[bspan[1]:]
        elif not props:
            bold = "<w:rPr><w:b/></w:rPr>"
        elif props.endswith("/>"):
            bold = props[:-2].rstrip() + "><w:b/></w:rPr>"
        else:
            # Merge the bold INTO the existing property bag. Word writes the
            # routine w:rsidRPr attribute on run properties, and CT_R allows
            # exactly ONE w:rPr child, so the old insert-a-second-<w:rPr>
            # splice produced a schema-invalid run (Word: "unreadable
            # content") for any rsid-carrying run.
            open_tag = re.match(r"<w:rPr(?=[\s/>])[^>]*>", props).group(0)
            bold = props.replace(open_tag, open_tag + "<w:b/>", 1)

        def with_text(txt: str, want: str) -> str:
            frag = run[:tm.start(2)] + xml_escape(txt) + run[tm.end(2):]
            fm = RPR_RE.search(frag)
            if fm:
                return frag[:fm.start()] + want + frag[fm.end():]
            om = re.match(r"<w:r\b[^>]*>", frag)
            return frag[:om.end()] + want + frag[om.end():]

        new_runs = with_text(head, bold)
        if tail:
            new_runs += with_text(tail, props)
        out = out.replace(run, new_runs, 1)
        if left <= 0:
            break
    return out


def _label_is_bold(para_xml: str) -> bool:
    """Is the `* Correspondence: ` label (up to the colon) actually bold?"""
    raw_text = text_of(para_xml)
    m = _CORRESP_RE.match(raw_text.strip())
    if not m:
        return False
    left = len(m.group(0)) + _correspondence_lead(para_xml)
    for run in re.findall(r"<w:r\b[\s\S]*?</w:r\s*>", para_xml):
        text = "".join(unesc(t) for t in re.findall(r"<w:t[^>]*>([^<]*)</w:t\s*>", run))
        if not text.strip():
            continue
        take = min(left, len(text))
        if take > 0 and not _run_is_bold(run):
            return False
        left -= take
        if left <= 0:
            return True
    return False


def _insert_ppr_extra(ppr_xml: str, extra: str) -> str:
    """Add template pPr children (spacing/ind/jc/rPr) in schema-safe positions."""
    if not extra:
        return ppr_xml
    # `w:pPrChange` (a recorded formatting change) is the LAST child of a pPr
    # and carries a nested `w:pPr` of its own: the `<w:rPr>` inside it is
    # revision RECORD, not this paragraph's property bag, so every edit below
    # stays in the part before it -- and a target with no direct rPr lands its
    # children there too, never after the change (CT_PPr's child order forbids
    # that).
    ci = ppr_xml.find("<w:pPrChange")
    head, change = (ppr_xml[:ci], ppr_xml[ci:]) if ci >= 0 else (ppr_xml, "")
    open_tag = re.match(r"<w:pPr(?=[\s/>])[^>]*>", head)
    if open_tag and open_tag.group(0).endswith("/>"):
        # `<w:pPr/>`: an empty property bag with no closing tag. Open it so the
        # template's children have a home; the old fallback appended a SECOND
        # pPr to the paragraph (CT_P allows one). The test is on the pPr's OWN
        # open tag -- a head that merely ENDS with a self-closing child
        # (`<w:pPr><w:jc w:val="center"/>`) is not an empty bag.
        return (open_tag.group(0)[:-2].rstrip() + ">" + extra + "</w:pPr>" + change)
    if re.search(r"<w:rPr(?=[\s>])", extra):
        # CT_PPr carries at most ONE w:rPr child, and it must sit after every
        # other pPr child except sectPr/pPrChange. The template's own rPr
        # REPLACES the paragraph's direct one -- the same way `_apply_ppr_extra`
        # drops the direct spacing/ind/jc before inserting -- so the existing
        # rPr is removed first. Splicing the template's rPr BESIDE the existing
        # one emitted two rPr children, schema-invalid OOXML that Word reports
        # as unreadable content (the shipped NeoHeteroclitic main text carries
        # exactly that on its affiliation and correspondence lines, and its
        # `docx validate` fails on it).
        head = re.sub(r"<w:rPr(?=[\s/>])[^>]*/>|<w:rPr(?=[\s>])[^>]*>[\s\S]*?</w:rPr\s*>",
                      "", head, count=1)
    rm = re.search(r"<w:rPr(?=[\s>])", head)
    if rm:
        head = head[:rm.start()] + extra + head[rm.start():]
    elif change:
        head = head + extra
    else:
        close = re.search(r"</w:pPr\s*>", head)
        if close is not None:
            head = head[:close.start()] + extra + head[close.start():]
    return head + change


def _para_child_span(para: str, tag: str):
    """(start, end) of a DIRECT live child of the paragraph's own pPr.

    `str.find(element)` matched an identical COMMENTED-OUT property before the
    live one, so a splice repaired the comment while `changes` claimed the live
    property was fixed (F012).
    """
    ps = _property_element_span(para, "pPr")
    if ps is None:
        return None
    ppr = para[ps[0]:ps[1]]
    span = _child_element_span(ppr, tag)
    if span is None:
        return None
    return ps[0] + span[0], ps[0] + span[1]


def _apply_ppr_extra(frag: str, extra: str) -> str:
    """Give a paragraph the TEMPLATE's own pPr children (its direct spacing)."""
    if not extra:
        return frag
    om = re.match(r"<w:p\b[^>]*>", frag)
    if not om:
        return frag
    # The paragraph's OWN pPr: a balanced span, so a nested `w:pPrChange`
    # (which carries a `</w:pPr>` of its own) is not mistaken for its end --
    # the lazy regex that stopped at the first `</w:pPr>` truncated the block
    # inside the recorded change and spliced the template's children into the
    # revision record. The same reader `ppr_of()` uses keeps a commented-out
    # copy from being taken for the live property bag.
    pm = _property_element_span(frag, "pPr")
    if pm is None:
        return frag[:om.end()] + f"<w:pPr>{extra}</w:pPr>" + frag[om.end():]
    s, e = pm
    block = frag[s:e]
    # The direct spacing/ind/jc the template replaces: confined to the part
    # BEFORE a recorded `w:pPrChange`, whose nested pPr is revision record
    # (stripping inside it edited the author's tracked formatting history).
    ci = block.find("<w:pPrChange")
    head, change = (block[:ci], block[ci:]) if ci >= 0 else (block, "")
    # Existing live children the template REPLACES (maxOccurs=1): remove them
    # before splicing the template's copies, or the result carries duplicates.
    head = re.sub(r"<w:(?:spacing|ind|jc|keepNext|keepLines)(?=[\s/>])[^>]*/>", "", head)
    return frag[:s] + _insert_ppr_extra(head + change, extra) + frag[e:]


def _looks_like_keyword_list(text: str) -> bool:
    """Whether the line after a bare `Keywords` heading IS the keyword list.

    The template uses ONE `Keywords: ...` line; when the heading is separate,
    the list is the single line under it. A list line is short and separated by
    commas/semicolons (or a middle dot/pipe), never a sentence: an Abstract
    body or a section's first paragraph that happens to follow the heading must
    keep its own style (F105).
    """
    t = str(text or "").strip()
    if not t or len(t.split()) > 40:
        return False
    if re.search(r"[.;!?]\s*$", t):
        return False
    return bool(re.search(r"[,;\u00b7|]", t))


def _looks_like_front_title(text: str) -> bool:
    """Whether a paragraph can be the document's TITLE (not body prose).

    The caller must ALSO require a genuine front-matter block (an author line,
    an Abstract/Keywords/Correspondence marker, or an already-Title first
    paragraph): a body-only enclosure whose first line is a short heading
    ("Extended scope statement") satisfies this shape test but is not a title.
    A real title is a short line without terminal sentence punctuation.
    """
    t = str(text or "").strip()
    if not t or len(t.split()) > 30:
        return False
    return not bool(re.search(r"[.!?]\s*$", t))


def _para_style_id(para: str) -> str:
    """The live `w:pStyle` value of a paragraph fragment ("" when unstyled)."""
    ppr = ppr_of(para)
    if not ppr:
        return ""
    span = _child_element_span(ppr, "pStyle")
    if span is None:
        return ""
    m = re.search(r'\bw:val\s*=\s*(["\'])(.*?)\1', ppr[span[0]:span[1]])
    return m.group(2) if m else ""


_AUTHOR_SECTION_WORDS = frozenset("""
supplementary supplemental supp figure figures fig figs table tables material
materials data method methods result results discussion conclusion conclusions
introduction background abstract keywords keyword reference references appendix
acknowledgements acknowledgments funding statement statements study studies
analysis model models clinical experimental section sections contents legend
legends note notes author authors contribution contributions
""".split())
_SECTION_CONNECTORS = frozenset("""
and or of the a an for in on to with from by
""".split())


def _looks_like_author_line(text: str) -> bool:
    """Whether a paragraph is an author/affiliation line, not body prose.

    The old heuristic accepted any short comma-bearing paragraph under 400
    chars, so the first body sentence of the 1b extended-scope enclosure was
    restyled AuthorList (F01/F-008). A body sentence ends with sentence
    punctuation and is typically longer; an author/affiliation line is a short
    name/affiliation fragment. `@` still disqualifies a correspondence line.
    Section/umbrella headings containing " and " (for example "Supplementary
    Figures and Tables") are not author lines (F04); a heading-shaped phrase is
    either entirely section/umbrella vocabulary or a comma-less phrase starting
    with a section word, so a real affiliation line containing "Clinical",
    "Data" or "Study" still qualifies (R02).
    """
    t = str(text or "").strip()
    if not t or len(t) >= 400 or "@" in t:
        return False
    if len(t.split()) > 20 or re.search(r"[.!?]\s*$", t):
        return False
    _words = [w.lower() for w in re.findall(r"[A-Za-z][A-Za-z'\-]*", t)]
    _content = [w for w in _words if w not in _SECTION_CONNECTORS]
    if _content and all(w in _AUTHOR_SECTION_WORDS for w in _content):
        return False
    if (_words and "," not in t and _words[0] in _AUTHOR_SECTION_WORDS):
        return False
    return "," in t or " and " in t


def _front_matter_styles(doc_xml: str, roles: dict, tpl_doc: str = "") -> tuple:
    """(xml, info): template front matter + the template's heading depth.

    Title on the first paragraph, AuthorList on the author line (bold),
    Abstract/Keywords as unnumbered front matter, headings deeper than the
    template's own depth demoted one level, and direct indents/spacing/
    alignment removed from all styled paragraphs so the template's styles own
    the typography. All ids come from the template.
    """
    title_id = roles.get("title") or ""
    author_id = roles.get("author") or ""
    headings = dict(roles.get("headings") or {})
    depth = int(roles.get("max_heading_level") or 2)
    layout = _template_front_layout(tpl_doc, roles) if tpl_doc else {}
    info = {"title": False, "authors": False, "abstract": False, "keywords": False,
            "correspondence": False, "deep_headings_demoted": 0}
    if not (title_id or author_id or headings):
        return doc_xml, info
    paras = paragraphs(doc_xml)
    entries = [(i, p) for i, p in enumerate(paras) if text_of(p[2]).strip()]
    if not entries:
        return doc_xml, info
    edits = []

    def style_para(idx, style, role=None):
        p0, p1, frag = paras[idx]
        new = _strip_direct_props(_set_para_style(frag, style), strip_num=True)
        if role and layout.get(role):
            new = _apply_ppr_extra(new, layout[role])
        edits.append((p0, p1, new))

    first_para = entries[0][1][2]
    _heading_style_ids = set(headings.values())
    author_idx = None
    if author_id:
        for idx, p in entries[1:4]:
            # A paragraph already carrying one of the template's heading
            # styles is never the author line (F04).
            if _para_style_id(p[2]) in _heading_style_ids:
                continue
            if _looks_like_author_line(text_of(p[2])):
                author_idx = idx
                break
    # Style a first-line Title ONLY for a document that carries a real
    # front-matter block. A body-only enclosure (for example the 1b
    # extended-scope statement) starts with a short heading followed by body
    # prose; it has no author line, front-matter marker or existing Title style
    # and must not be restyled as a manuscript (F01/R01).
    has_front_block = bool(
        author_idx is not None
        or (title_id and _para_style_id(first_para) == title_id)
        or (roles.get("custom_first_style")
            and _looks_like_front_title(text_of(first_para)))
        or any(
            (lambda t: t.lower() == "abstract" or t.lower() == "keywords"
             or t.lower().startswith("keywords:")
             or t.lower().startswith("keywords :")
             or bool(_CORRESP_RE.match(t)))(text_of(p[2]).strip())
            for _idx, p in entries[1:]))
    if title_id and has_front_block \
            and _looks_like_front_title(text_of(first_para)) \
            and _para_style_id(first_para) not in _heading_style_ids:
        style_para(entries[0][0], title_id)
        info["title"] = True
    if author_id and author_idx is not None:
        style_para(author_idx, author_id)
        info["authors"] = True
    kw_heading = None
    kw_pending = False
    front_style = author_id
    if not front_style:
        # 'AuthorList' is not a style that exists just because this code names
        # it: when the template resolves no author style, pointing the
        # Abstract/Keywords paragraphs at that literal id produced a package
        # referencing an undefined style (F27). Leave their own style alone and
        # record the named gap instead.
        info["front_matter_gap"] = (
            "the template defines no author/front-matter style; the Abstract and "
            "Keywords paragraphs keep their own style (no pStyle was invented)")
    for idx, p in entries:
        t = text_of(p[2]).strip()
        low = t.lower()
        if low == "abstract":
            kw_pending = False
            if front_style:
                style_para(idx, front_style, "abstract_head")
                info["abstract"] = True
        elif low == "keywords":
            kw_heading = idx
            kw_pending = False
            if front_style:
                style_para(idx, front_style)
                kw_pending = True
        elif low.startswith("keywords:") or low.startswith("keywords :"):
            kw_pending = False
            if front_style:
                style_para(idx, front_style)
                info["keywords"] = True
        elif kw_pending:
            # The template uses ONE "Keywords: ..." line; styling the heading and
            # the list keeps the TEXT byte-identical (the merge itself is a
            # content edit the review/rewrite sessions are told to make). Only
            # the IMMEDIATE list line is styled: the Abstract body (or any other
            # body paragraph) that follows the heading keeps its own style and
            # is not reported as a keyword list.
            if front_style and _looks_like_keyword_list(t):
                style_para(idx, front_style)
                info["keywords"] = True
            kw_pending = False
    # The FIRST page's block order and its direct spacing come from the template:
    # the affiliation lines (before=240/after=0) and the correspondence block
    # (* Correspondence: in BOLD, then the name and the email on their own lines).
    affil = 0
    after_front = len(paras)
    for idx, p in entries:
        t = text_of(p[2]).strip()
        if _CORRESP_RE.match(t) or t.lower() == "abstract" or t.lower().startswith("keywords"):
            after_front = min(after_front, idx)
    for idx, p in entries:
        t = text_of(p[2]).strip()
        if _CORRESP_RE.match(t):
            p0, p1, frag = p
            new = _strip_direct_props(frag, strip_num=True)
            if layout.get("correspondence"):
                new = _apply_ppr_extra(new, layout["correspondence"])
            new = _bold_label_runs(new)
            if new != frag:
                edits.append((p0, p1, new))
            info["correspondence"] = True
        elif idx < after_front and re.match(r"^\d+[A-Z]", t):
            affil += 1
            role = "affiliation_first" if affil == 1 else "affiliation_rest"
            if layout.get(role):
                p0, p1, frag = p
                new = _strip_direct_props(frag, strip_num=True)
                new = _apply_ppr_extra(new, layout[role])
                if new != frag:
                    edits.append((p0, p1, new))
    deep = {sid: level for level, sid in headings.items() if level > depth}
    for idx, p in enumerate(paras):
        pstyle = para_style(p[2])
        if pstyle in deep:
            level = deep[pstyle]
            target = headings.get(level - 1) or headings.get(depth)
            if target:
                p0, p1, frag = p
                edits.append((p0, p1, _strip_direct_props(
                    _set_para_style(frag, target), strip_num=False)))
                info["deep_headings_demoted"] += 1
    styled = {sid for sid in (title_id, author_id, roles.get("caption"),
                              *headings.values()) if sid}
    for idx, p in enumerate(paras):
        if para_style(p[2]) in styled:
            p0, p1, frag = p
            new = _strip_direct_props(frag, strip_num=(para_style(frag) ==
                                                       "AuthorList"))
            if new != frag:
                edits.append((p0, p1, new))
    if edits:
        # `apply_edits` is only correct for DISJOINT spans. Two passes here (the
        # front-matter roles, then the styled-paragraph strip) can append an edit
        # for the SAME paragraph twice -- e.g. an Abstract heading already styled
        # AuthorList, or a demoted deep heading -- and the second replacement is
        # computed from the unedited fragment, so splicing it at the original
        # offsets removes the text the first replacement inserted. Keep the FIRST
        # (richer: style + template layout) edit per span.
        seen_spans, deduped = set(), []
        for e in edits:
            if (e[0], e[1]) in seen_spans:
                continue
            seen_spans.add((e[0], e[1]))
            deduped.append(e)
        doc_xml = apply_edits(doc_xml, deduped)
    return doc_xml, info


def _strip_direct_props(frag: str, strip_num: bool = False) -> str:
    """Remove direct ind/spacing/jc from the paragraph's LIVE `w:pPr` only.

    The old global regexes also deleted revision history
    (`w:pPrChange`/`w:rPrChange`) and a run's character spacing
    (`w:rPr/w:spacing`), which is not paragraph geometry. `child_elem` returns
    a DIRECT child of the live pPr, so neither is touched. The pPr is located by
    the same balanced reader `ppr_of()` uses (a commented-out copy before it is
    not the live element and is left byte-identical).
    """
    span = _property_element_span(frag, "pPr")
    if span is not None:
        s, e = span
        new_ppr = frag[s:e]
        for tag in ("ind", "spacing", "jc"):
            el = child_elem(new_ppr, tag)
            while el is not None:
                new_ppr = new_ppr.replace(el, "", 1)
                el = child_elem(new_ppr, tag)
        if strip_num:
            el = child_elem(new_ppr, "numPr")
            while el is not None:
                new_ppr = new_ppr.replace(el, "", 1)
                el = child_elem(new_ppr, "numPr")
        frag = frag[:s] + new_ppr + frag[e:]
    return frag


def _apply_front_refs(doc_xml: str, front: dict) -> tuple:
    """(xml, applied): point the document's sections at the venue headers/footers.

    Page 1 is governed by the FIRST `w:sectPr` (see `first_section_props`), so
    the template's first-page furniture -- `w:titlePg`, the "first" role and the
    default/even fallbacks -- lands THERE. Every later section gets the
    template's default/even roles but NOT `w:titlePg`: its pages continue the
    run with the venue's running head / page-number footer instead of repeating
    the title page's logo header. Writing only the LAST section (the old
    behaviour) left page 1 in the author's own furniture.
    """
    # A self-closing `<w:sectPr .../>` IS the page-1 section (see
    # `first_section_props`): skipping it put the venue's logo/title-page
    # furniture on the BODY section while page 1 kept the author's own.
    sects = list(SECT_READ_RE.finditer(_mask_noncontent(doc_xml)))
    if not sects:
        return doc_xml, False
    refs_all, refs_body = "", ""
    replaced = set()
    for key, tag, typ in (("header_default_rid", "headerReference", "default"),
                          ("header_first_rid", "headerReference", "first"),
                          ("header_even_rid", "headerReference", "even"),
                          ("footer_default_rid", "footerReference", "default"),
                          ("footer_first_rid", "footerReference", "first"),
                          ("footer_even_rid", "footerReference", "even")):
        if front.get(key):
            ref = f'<w:{tag} w:type="{typ}" r:id="{front[key]}"/>'
            refs_all += ref
            replaced.add((tag, typ))
            if typ != "first":
                refs_body += ref
    out = doc_xml
    for idx in range(len(sects) - 1, -1, -1):       # backwards: offsets stay valid
        m = sects[idx]

        def keep_source_ref(rm):
            """Drop a reference only where the template supplies that role.

            The old blanket strip deleted the manuscript's running head when the
            template carried only a footer (or only a default header): no
            replacement was inserted and the header part was left orphaned while
            the caller was told the headers/footers were preserved.
            """
            tag = rm.group(1) + "Reference"
            typ = attr_of(rm.group(0), "w:type") or "default"
            return "" if (tag, typ) in replaced else rm.group(0)

        # `w:sectPrChange` is revision history: its nested old section must stay
        # byte-identical. Apply the substitutions/splices only to the LIVE part
        # and re-attach the record unchanged. The span offsets come from the
        # masked copy, but the bytes edited are the ORIGINAL section: a comment
        # or tracked deletion inside it must survive byte-for-byte (the
        # header/footer regexes must not rewrite a reference inside a comment).
        body, runs = _protect_noncontent(doc_xml[m.start():m.end()])
        change = _SECT_CHANGE_RE.search(body)
        history = ""
        if change is not None:
            history = body[change.start():]
            body = body[:change.start()]
        body = re.sub(
            r"<w:(header|footer)Reference(?=[\s/>])[^>]*(?:/>|>\s*</w:\1\s*>)",
            keep_source_ref, body)
        body = re.sub(r"<w:titlePg[^>]*/>", "", body)
        # The OPENING tag only: `[^>]*` greedily consumed the `/` of a legal
        # `<w:sectPr att="x"/>`, so the references were inserted AFTER the
        # self-closing element -- as siblings of `w:sectPr`, which is
        # schema-invalid OOXML -- instead of inside it.
        om = re.match(r"<w:sectPr(?=[\s>])(?:[^>/]|/(?!>))*>", body)
        if om:
            body = body[:om.end()] + (refs_all if idx == 0 else refs_body) + body[om.end():]
        else:
            # A self-closing empty section: expand it so the references land
            # INSIDE the element instead of after its `/>`.
            body = (body[:body.rfind("/>")].rstrip() + ">"
                    + (refs_all if idx == 0 else refs_body) + "</w:sectPr>")
        if idx == 0 and "<w:titlePg" not in body:
            # CT_SectPr's ordered tail after titlePg is textDirection, bidi,
            # rtlGutter, docGrid, printerSettings. Anchoring only on docGrid or
            # the closing tag put titlePg AFTER textDirection/bidi/rtlGutter,
            # where Word reads the section as schema-invalid.
            at = None
            close = re.search(r"</w:sectPr\s*>", body)
            if close is not None:
                at = close.start()
            elif change is not None:
                # The live close sits in the split-off `w:sectPrChange`
                # history, so the live section has no close to anchor on. Its
                # end is `change.start()` in the original section: insert
                # before the record, exactly where the live close used to be
                # (R02).
                at = len(body)
            for tag in ("textDirection", "bidi", "rtlGutter", "docGrid",
                        "printerSettings"):
                t = body.find(f"<w:{tag}")
                if t != -1 and (at is None or t < at):
                    at = t
            if at is not None:
                body = body[:at] + "<w:titlePg/>" + body[at:]
        body += history
        body = _restore_noncontent(body, runs)
        out = out[:m.start()] + body + out[m.end():]
    if refs_all:
        root = re.search(r"<w:document\b[^>]*>", out)
        if root and not re.search(r"xmlns:r\s*=", root.group(0)):
            out = out.replace(
                root.group(0), root.group(0)[:-1] + ' xmlns:r="http://schemas.'
                'openxmlformats.org/officeDocument/2006/relationships">', 1)
    return out, True


def _with_even_odd_headers(parts: dict) -> bool:
    """Make `word/settings.xml` carry `w:evenAndOddHeaders` (the parity switch).

    A template that defines even-page headers/footers only renders them when the
    document turns this setting on. The element is inserted where the schema --
    and the templates themselves -- put it: immediately before
    `w:characterSpacingControl`, or before the first later element present.
    Returns True when the setting was added (the package is modified in place).
    """
    ct, ct_encode = _ooxml_part_codec(parts.get("[Content_Types].xml", b""))
    settings = parts.get("word/settings.xml")
    if settings is None:
        parts["word/settings.xml"] = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/'
            '2006/main"><w:evenAndOddHeaders/></w:settings>').encode("utf-8")
        if not _ct_has_partname(ct, "/word/settings.xml"):
            ct = ct.replace(
                "</Types>", '<Override PartName="/word/settings.xml" ContentType='
                            '"application/vnd.openxmlformats-officedocument.wordprocessingml.'
                            'settings+xml"/></Types>')
            parts["[Content_Types].xml"] = ct_encode(ct)
        rels, rels_encode = _ooxml_part_codec(
            parts.get("word/_rels/document.xml.rels", b""))
        if "relationships/settings" not in rels:
            used = set(re.findall(r"\bId\s*=\s*[\"']([^\"']+)[\"']", rels))
            n = 3001
            while f"rId{n}" in used:
                n += 1
            mclose = re.search(r"</Relationships\s*>", rels)
            if mclose is not None:
                rels = (rels[:mclose.start()]
                        + f'<Relationship Id="rId{n}" Type="http://schemas.openxmlformats.org/'
                          f'officeDocument/2006/relationships/settings" Target="settings.xml"/>'
                        + rels[mclose.start():])
                parts["word/_rels/document.xml.rels"] = rels_encode(rels)
        return True
    text, settings_encode = _ooxml_part_codec(settings)
    if is_on(text, "evenAndOddHeaders"):
        return False
    live = elem(text, "evenAndOddHeaders")
    if live is not None:
        # Present but explicitly OFF (`w:val="0"`): flip it on in place; adding
        # a second element would be invalid and the original would still win.
        parts["word/settings.xml"] = settings_encode(
            text.replace(live, "<w:evenAndOddHeaders/>", 1))
        return True
    element = "<w:evenAndOddHeaders/>"
    anchors = [i for i in (text.find("<w:characterSpacingControl"),
                           text.find("<w:footnotePr"),
                           text.find("<w:endnotePr"),
                           text.find("<w:compat"),
                           text.find("<w:rsids"))
               if i != -1]
    if anchors:
        i = min(anchors)
        text = text[:i] + element + text[i:]
    else:
        i = text.find("<w:defaultTabStop")
        j = text.find("/>", i) if i != -1 else -1
        if j != -1:
            text = text[:j + 2] + element + text[j + 2:]
        else:
            cm = re.search(r"</w:settings\s*>", text)
            if cm is None:
                # No live close to anchor on: refuse rather than report a
                # setting that was never written (F092).
                return False
            text = text[:cm.start()] + element + text[cm.start():]
    if element not in text:
        return False
    parts["word/settings.xml"] = settings_encode(text)
    return True


_NUMBERING_GROUP_RE = re.compile(
    r"<w:(numPicBullet|abstractNum|num|numIdMacAtCleanup)(?=[\s/>])")


def _reorder_numbering_groups(xml: str, pics: str, abstracts: str, nums: str) -> str:
    """Rebuild `word/numbering.xml` with the carried blocks in schema order.

    CT_Numbering is a strict sequence (`numPicBullet*`, `abstractNum*`,
    `num*`, `numIdMacAtCleanup?`); splicing the carried definitions before
    `</w:numbering>` leaves an `abstractNum` after the template's own `num`
    whenever the template already defined one, and Word/`docx validate` refuses
    the part. Each existing top-level block keeps its bytes; only the group
    order changes, and the three carried groups join their own group.
    """
    _cm = re.search(r"</w:numbering\s*>", xml)
    close_at = _cm.start() if _cm is not None else -1
    open_m = re.search(r"<w:numbering(?=[\s/>])[^>]*>", xml)
    if close_at == -1 or not open_m:
        return xml
    inner = xml[open_m.end():close_at]
    entries, other = [], []
    pos = 0
    for m in _NUMBERING_GROUP_RE.finditer(inner):
        if m.start() > pos:
            other.append(inner[pos:m.start()])
        open_end = (m.end() if inner[m.end() - 1:m.end()] == ">"
                    else inner.find(">", m.end()) + 1)
        if inner[open_end - 2:open_end] == "/>":
            end = open_end
        else:
            close_m = re.search(rf"</w:{m.group(1)}\s*>", inner[open_end:])
            close = open_end + close_m.start() if close_m else -1
            end = close + len(close_m.group(0)) if close_m else open_end
        entries.append((m.group(1), inner[m.start():end]))
        pos = end
    if pos < len(inner):
        other.append(inner[pos:])
    groups = {k: [] for k in ("numPicBullet", "abstractNum", "num", "numIdMacAtCleanup")}
    for tag, block in entries:
        groups[tag].append(block)
    # Anything that is not a numbering group (comments, whitespace) is kept,
    # appended at the end: XML comments are legal between the sequence
    # children, and silently dropping them would be a data loss of its own.
    return (xml[:open_m.end()]
            + "".join(groups["numPicBullet"]) + pics
            + "".join(groups["abstractNum"]) + abstracts
            + "".join(groups["num"]) + nums
            + "".join(groups["numIdMacAtCleanup"])
            + "".join(other)
            + xml[close_at:])


def _numbering_block(numbering: str, tag: str, id_attr: str, wanted: str) -> str:
    """The balanced `<w:tag ...>` definition whose `id_attr` equals `wanted`.

    The value may be single- or double-quoted and the attribute may sit in any
    order; a lazy exact-quote regex read neither. `_element_spans_by_name`
    balances the element and skips commented-out copies.
    """
    for start, end in _element_spans_by_name(numbering, tag):
        block = numbering[start:end]
        open_tag = re.match(rf"<w:{tag}(?=[\s/>])[^>]*>", block)
        if open_tag and attr_of(open_tag.group(0), id_attr) == wanted:
            return block
    return ""


def _merge_source_lists(parts: dict, src_numbering: str, doc_part_re) -> dict:
    """Keep the source's list definitions that the template does not define.

    `apply_word_template` swaps the template's `word/numbering.xml` in; a
    paragraph whose DIRECT `w:numPr` names a source numId the template does not
    define then points at nothing and Word silently drops its bullet/number.
    Copy those definitions into the template's part under fresh ids (fresh
    abstractNum/num/picture-bullet ids, so nothing can collide) and rewrite the
    document's references. Returns {old numId: new numId} for what it carried;
    a numId the template DOES define keeps the template's definition.
    """
    tpl_numbering = _ooxml_part_codec(parts.get("word/numbering.xml", b""))[0]
    if not tpl_numbering or not re.search(r"</w:numbering\s*>", tpl_numbering):
        return {}
    doc_names = [n for n in sorted(parts) if doc_part_re.fullmatch(n)]
    referenced = set()
    for name in doc_names:
        for tag in re.findall(r"<w:numId(?=[\s/>])[^>]*>",
                              _ooxml_part_codec(parts[name])[0]):
            val = attr_of(tag, "w:val")
            if val is not None and val.strip().isdigit():
                referenced.add(val.strip())
    defined = set()
    for tag in re.findall(r"<w:num(?=[\s/>])[^>]*>", tpl_numbering):
        val = attr_of(tag, "w:numId")
        if val is not None:
            defined.add(val.strip())
    missing = sorted(referenced - defined, key=lambda s: (len(s), s))
    if not missing:
        return {}
    both = tpl_numbering + src_numbering
    # Bound every numbering id before int(): a 5000-digit attribute in an
    # untrusted template raised ValueError out of apply_word_template.
    next_abs = max((_pdf_small_int(x) or 0 for x in re.findall(
        r"w:abstractNumId\s*=\s*[\"'](\d+)[\"']", both)), default=0) + 1
    next_num = max((_pdf_small_int(x) or 0 for x in re.findall(
        r"<w:num(?=[\s/>])[^>]*w:numId\s*=\s*[\"'](\d+)[\"']", both)), default=0) + 1
    next_pic = max((_pdf_small_int(x) or 0 for x in re.findall(
        r"w:numPicBulletId\s*=\s*[\"'](\d+)[\"']", both)), default=0) + 1
    abs_map, abs_blocks, num_blocks, pic_blocks = {}, [], [], []
    num_map = {}
    for old_num in missing:
        num_block = _numbering_block(src_numbering, "num", "w:numId", old_num)
        if not num_block:
            continue
        abs_ref = elem_val(num_block, "abstractNumId")
        if not abs_ref:
            continue
        old_abs = abs_ref
        if old_abs not in abs_map:
            abs_block = _numbering_block(src_numbering, "abstractNum",
                                         "w:abstractNumId", old_abs)
            if not abs_block:
                continue
            new_abs = str(next_abs)
            next_abs += 1
            block = re.sub(
                r"(<w:abstractNum(?=[\s/>])[^>]*w:abstractNumId\s*=\s*)([\"'])[^\"']*\2",
                lambda m: m.group(1) + m.group(2) + new_abs + m.group(2),
                abs_block, count=1)
            # a picture-bullet level references a numPicBullet element that must
            # travel with the copied list (schema order: numPicBullet, abstractNum, num)
            pic_map = {}
            for pic_tag in re.finditer(r"<w:lvlPicBulletId(?=[\s/>])[^>]*>", block):
                pid = attr_of(pic_tag.group(0), "w:val")
                if not pid:
                    continue
                pic = _numbering_block(src_numbering, "numPicBullet",
                                       "w:numPicBulletId", pid)
                if not pic:
                    continue
                new_pid = str(next_pic)
                next_pic += 1
                pic_map[pid] = new_pid
                pic_blocks.append(re.sub(
                    r"(<w:numPicBullet(?=[\s/>])[^>]*w:numPicBulletId\s*=\s*)([\"'])[^\"']*\2",
                    lambda m: m.group(1) + m.group(2) + new_pid + m.group(2),
                    pic, count=1))
            for pid, new_pid in pic_map.items():
                block = re.sub(
                    rf"(<w:lvlPicBulletId(?=[\s/>])[^>]*w:val\s*=\s*)([\"']){re.escape(pid)}\2",
                    lambda m: m.group(1) + m.group(2) + new_pid + m.group(2), block)
            abs_map[old_abs] = new_abs
            abs_blocks.append(block)
        new_num = str(next_num)
        next_num += 1
        carried = re.sub(
            r"(<w:abstractNumId(?=[\s/>])[^>]*w:val\s*=\s*)([\"'])[^\"']*\2",
            lambda m: m.group(1) + m.group(2) + abs_map[old_abs] + m.group(2),
            num_block, count=1)
        carried = re.sub(
            r"(<w:num(?=[\s/>])[^>]*w:numId\s*=\s*)([\"'])[^\"']*\2",
            lambda m: m.group(1) + m.group(2) + new_num + m.group(2),
            carried, count=1)
        num_blocks.append(carried)
        num_map[old_num] = new_num
    if not num_map:
        return {}
    # ECMA-376 requires the numbering part's children in schema order:
    # numPicBullet*, abstractNum*, num*, numIdMacAtCleanup?. Appending the three
    # groups at the end is only correct when the template has no w:num yet --
    # a template that already defines one made the merged part run
    # `abstractNum, num, abstractNum, num`, and `docx validate` rejected it
    # ("abstractNum: This element is not expected. Expected is num").
    _num_xml, _num_encode = _ooxml_part_codec(parts["word/numbering.xml"])
    parts["word/numbering.xml"] = _num_encode(_reorder_numbering_groups(
        _num_xml, "".join(pic_blocks), "".join(abs_blocks), "".join(num_blocks)))
    for name in doc_names:
        xml, _doc_encode = _ooxml_part_codec(parts[name])
        new_xml = re.sub(
            r"(<w:numId(?=[\s/>])[^>]*w:val\s*=\s*)([\"'])(\d+)\2",
            lambda m: (m.group(1) + m.group(2)
                       + num_map.get(m.group(3), m.group(3)) + m.group(2)), xml)
        if new_xml != xml:
            parts[name] = _doc_encode(new_xml)
    return num_map


def apply_word_template(src: Path, out: Path, template: Path, containers=()) -> dict:
    """Restyle one DOCX into the venue's official Word template.

    The template's styles/theme/font table/numbering REPLACE the manuscript's
    (the names are mapped by style NAME, so a manuscript that uses its own ids
    still lands on the template's Heading 1/2, Title, Caption, ...), the
    template's page geometry is adopted, and the direct fonts/sizes/spacing/
    indentation that would otherwise override the styles are dropped on
    styled paragraphs. A heading the source only DIRECT-formatted (a short bold
    line above the body size, no paragraph style) is first retagged onto the
    template's Heading 1..N (`headings_retagged`), so the strip below cannot
    flatten it into body text and the template's heading styles -- and their
    numbering -- actually apply. Content, media, fields, headers/footers and
    relationships are preserved; the document TEXT must be byte-identical
    (reported as `text_unchanged`, and the caller keeps the original when it is
    not).
    """
    # A FIFO/socket/device named as either package wedges ZipFile(); a named
    # path is a DOCX only when it is a regular file.
    problem = _input_file_problem(src) or _input_file_problem(template)
    if problem:
        return {"file": str(src), "ok": False,
                "error": f"unreadable DOCX package: {problem}"}
    try:
        with zipfile.ZipFile(src) as spkg, zipfile.ZipFile(template) as tpkg:
            tnames = set(tpkg.namelist())
            if "word/styles.xml" not in tnames or "word/document.xml" not in tnames:
                return {"file": str(src), "ok": False,
                        "error": "the template is not a readable Word template "
                                 "(word/styles.xml / word/document.xml missing)"}
            # Both packages are untrusted: the budget check runs BEFORE the
            # whole-package read below, and every XML part is refused when it
            # carries a DTD/entity declaration.
            problem = _docx_zip_problem(spkg) or _docx_zip_problem(tpkg)
            if problem:
                return {"file": str(src), "ok": False,
                        "error": f"unreadable DOCX package: {problem}"}
            # A repeated member name is an AMBIGUOUS package: the dict below
            # would silently keep the LAST copy and the rewrite would publish
            # it with ok=True, so readers that pick the earlier copy disagree
            # about what the document is. Refuse it, exactly as the strip/
            # refresh helpers already do.
            problem = (_docx_duplicate_member_problem(spkg)
                       or _docx_duplicate_member_problem(tpkg))
            if problem:
                return {"file": str(src), "ok": False,
                        "error": f"unreadable DOCX package: {problem}"}
            parts = {i.filename: _docx_part_bytes(spkg, i.filename)
                     for i in spkg.infolist()}
            for name, data in parts.items():
                if name.lower().endswith((".xml", ".rels")):
                    problem = _docx_entity_problem(data, name)
                    if problem:
                        return {"file": str(src), "ok": False,
                                "error": f"unreadable DOCX package: {problem}"}
            # The TEMPLATE is untrusted input too: its parts must be refused
            # before the first ET.parse, not only in the later guarded reader.
            # The template's styles.xml used to reach _style_index (which
            # expands internal entities) before any DTD/entity check ran.
            for name in sorted(tnames):
                if name.lower().endswith((".xml", ".rels")):
                    problem = _docx_entity_problem(_docx_part_bytes(tpkg, name), name)
                    if problem:
                        return {"file": str(src), "ok": False,
                                "error": f"unreadable DOCX template: {problem}"}
            src_styles = ooxml_part_text(parts.get("word/styles.xml", b""))
            src_numbering = ooxml_part_text(parts.get("word/numbering.xml", b""))
            tpl_styles = ooxml_part_text(_docx_part_bytes(tpkg, "word/styles.xml"))
            s_by_id, _s_names = _style_index(src_styles)
            t_by_id, t_by_name = _style_index(tpl_styles)
            mapping = {}
            collided = {}
            for sid, (typ, key) in s_by_id.items():
                # Name first: style ids are document-local, so the same id in two
                # packages can name unrelated styles. The old id-first branch
                # silently restyled a body paragraph as the template's Title when
                # the ids happened to coincide.
                if (typ, key) in t_by_name:
                    mapping[sid] = t_by_name[(typ, key)]
                elif sid in t_by_id:
                    if t_by_id[sid][1] == key:
                        mapping[sid] = sid
                    else:
                        # Same id, different NAME = a different style that only
                        # shares the identifier. Carry the manuscript's own
                        # definition under a fresh id and point its references
                        # there, instead of silently applying the template's
                        # unrelated style.
                        used = set(t_by_id) | set(t_by_name.values()) | set(mapping.values())
                        fresh, n = f"{sid}_ms", 1
                        while fresh in used:
                            n += 1
                            fresh = f"{sid}_ms{n}"
                        mapping[sid] = fresh
                        collided[sid] = fresh
            mapped_ids = set(mapping.values())
            copied = []
            for name in ("word/styles.xml", "word/fontTable.xml", "word/numbering.xml"):
                if name in tnames:
                    parts[name] = _docx_part_bytes(tpkg, name)
                    copied.append(name)
            for name in sorted(tnames):
                if name.startswith("word/theme/"):
                    parts[name] = _docx_part_bytes(tpkg, name)
                    copied.append(name)
            tpl_doc = ooxml_part_text(_docx_part_bytes(tpkg, "word/document.xml"))

            # A manuscript-only style the document still references must survive
            # the styles.xml replacement (otherwise its pStyle/rStyle points at
            # a definition that no longer exists). COMMENTS carry pStyle too and
            # are copied verbatim, so they belong to the same inventory: a style
            # used only by a comment was dropped and the comment then pointed at
            # an undefined style while the report claimed success.
            doc_part_re = re.compile(
                r"word/(?:document|header[^/]*|footer[^/]*|footnotes|endnotes|comments)\.xml")
            ref_ids = set()
            for name in sorted(parts):
                if doc_part_re.fullmatch(name):
                    xml = ooxml_part_text(parts[name])
                    # Decode the XML attribute value, matching the style ids
                    # read through attr_of below: a referenced id containing
                    # `&amp;` compared raw and its style could be dropped (F23).
                    ref_ids |= {unesc(m.group("val"))
                                for m in _STYLE_REF_RE.finditer(xml)}
            kept_styles = []
            style_blocks = []
            for start, end in _element_spans_by_name(src_styles, "style"):
                cand = src_styles[start:end]
                om = re.match(r"<w:style(?=[\s/>])[^>]*>", cand)
                if om is not None:
                    style_blocks.append((attr_of(om.group(0), "w:styleId"), cand))
            for sid in sorted((ref_ids - set(t_by_id) - set(mapping)) | set(collided)):
                # Read the style id through attr_of: a legal single-quoted
                # `w:styleId='X'` was not found by the double-quote-only regex,
                # so a manuscript-only style was dropped while the document
                # still referenced it (F048).
                block = next((b for (bsid, b) in style_blocks if bsid == sid), None)
                if block is not None:
                    if sid in collided:
                        block = re.sub(
                            rf"w:styleId\s*=\s*([\"']){re.escape(sid)}\1",
                            lambda mm: "w:styleId=" + mm.group(1)
                            + _xml_attr_value(collided[sid]) + mm.group(1),
                            block, count=1)
                    kept_styles.append(block)
            if kept_styles:
                # Splice before the LIVE close, which may be spelled `</w:styles >`
                # (XML allows whitespace before `>`): an exact-close replace was a
                # silent no-op, so the manuscript's style was dropped while the
                # document kept referencing it.
                mclose = re.search(r"</w:styles\s*>", tpl_styles)
                if mclose:
                    tpl_styles = (tpl_styles[:mclose.start()] + "".join(kept_styles)
                                  + tpl_styles[mclose.start():])
                    parts["word/styles.xml"] = _ooxml_part_codec(
                        parts["word/styles.xml"])[1](tpl_styles)

            remapped = stripped = carried_lists = 0
            page_ok = False
            front_info = {}
            headings_retagged = []
            roles = template_style_roles(template)
            for name in sorted(parts):
                if not doc_part_re.fullmatch(name):
                    continue
                original = parts[name]
                xml = ooxml_part_text(original)
                new_xml, n = _remap_style_refs(xml, mapping)
                remapped += n
                retag_styles = set()
                if name == "word/document.xml":
                    # Heading STYLE first, then strip: a source heading that only
                    # carries direct formatting must not be flattened into body
                    # text by the strip below.
                    new_xml, headings_retagged = _retag_headings(new_xml, roles, containers)
                    retag_styles = {t["style"] for t in headings_retagged}
                # A paragraph whose style exists in the template follows that
                # style: drop the direct geometry/typography that would hide it.
                edits = []
                for p0, p1, para in paragraphs(new_xml):
                    pstyle = para_style(para)
                    # The reference was already rewritten to the TEMPLATE id, so
                    # test against the mapped ids, not the manuscript's old ids.
                    # An UNSTYLED paragraph also follows the template's default
                    # (Normal/theme) once its direct font/size/spacing overrides
                    # are gone; a paragraph with an unmapped custom style is left
                    # alone (there is no template equivalent to fall back to).
                    if pstyle and pstyle not in mapped_ids and pstyle not in retag_styles:
                        continue
                    stripped_para, k = _strip_direct_format(para)
                    if k:
                        stripped += k
                        edits.append((p0, p1, stripped_para))
                if edits:
                    new_xml = apply_edits(new_xml, edits)
                if name == "word/document.xml":
                    new_xml, page_ok = _adopt_page_geometry(new_xml, tpl_doc)
                    new_xml, front_info = _front_matter_styles(new_xml, roles, tpl_doc)
                if new_xml != xml:
                    # Keep the part's own encoding: UTF-8 bytes under an
                    # `encoding="UTF-16"` declaration are an unreadable part.
                    parts[name] = _ooxml_part_codec(original)[1](new_xml)
            if "word/numbering.xml" in copied and src_numbering:
                carried_lists = len(_merge_source_lists(parts, src_numbering, doc_part_re))
            front_parts = _template_front_parts(tpkg, parts, tnames)
            if front_parts:
                doc_xml = ooxml_part_text(parts["word/document.xml"])
                doc_xml, refs_ok = _apply_front_refs(doc_xml, front_parts)
                if refs_ok:
                    parts["word/document.xml"] = _ooxml_part_codec(
                        parts["word/document.xml"])[1](doc_xml)
                if front_parts.get("even_odd"):
                    _with_even_odd_headers(parts)
            _write_zip_parts_atomic(out, parts)
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError,
            NotImplementedError, zlib.error, EOFError) as e:
        return {"file": str(src), "ok": False, "error": f"{type(e).__name__}: {e}"}

    def _text(p: Path) -> str:
        with zipfile.ZipFile(p) as z:
            raw = _docx_xml_part_guarded(z, "word/document.xml")
        xml = ooxml_part_text(raw)
        return "\n".join(t for t in (text_of(par[2]) for par in paragraphs(xml)) if t.strip())

    try:
        text_ok = _text(src) == _text(out)
        with zipfile.ZipFile(out) as z:
            # Parse EVERY XML/rels part the package now carries, not only the
            # document/styles/settings/numbering set: a malformed copied
            # header/footer part (or a rels/content-types part written here)
            # used to ship inside an ok:true report. `[Content_Types].xml` is
            # an .xml part and is covered by the same walk.
            check_parts = [n for n in z.namelist()
                           if n.lower().endswith((".xml", ".rels"))]
            for name in check_parts:
                ET.fromstring(_docx_xml_part_guarded(z, name))
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError,
            NotImplementedError, zlib.error, EOFError) as e:
        return {"file": str(src), "ok": False, "error": f"verification failed: {e}"}
    changes = [f"copied {len(copied)} template part(s)",
               f"remapped {remapped} style reference(s)"]
    if carried_lists:
        changes.append(f"carried {carried_lists} source list definition(s) the template "
                       f"does not define")
    if stripped:
        changes.append(f"removed {stripped} direct formatting propert(ies)")
    if page_ok:
        changes.append("adopted the template page geometry")
    if front_info.get("title"):
        changes.append("front matter: article title -> Title (centered)")
    if front_info.get("authors"):
        changes.append("front matter: author line -> AuthorList (bold)")
    if front_info.get("abstract"):
        changes.append("front matter: Abstract -> unnumbered AuthorList")
    if front_info.get("keywords"):
        changes.append("front matter: Keywords -> the template's front-matter style")
    if front_info.get("front_matter_gap"):
        changes.append("front matter gap: " + str(front_info["front_matter_gap"]))
    if front_info.get("deep_headings_demoted"):
        changes.append(f"demoted {front_info['deep_headings_demoted']} heading(s) deeper than "
                       f"the template's own depth")
    if headings_retagged:
        changes.append(f"tagged {len(headings_retagged)} directly-formatted heading(s) with the "
                       f"template's heading styles")
    if collided:
        changes.append(
            "kept the manuscript's own definition for " + str(len(collided))
            + " style id(s) the template reuses for a differently named style ("
            + ", ".join(sorted(collided)) + ")")
    if front_parts:
        # Describe what was actually copied: a template with no logo header
        # still made the old line claim "first-page header (logo)".
        got = []
        if front_parts.get("logo"):
            got.append("first-page header (logo)")
        elif front_parts.get("header_first"):
            got.append("first-page header")
        if front_parts.get("header_default"):
            got.append("default header")
        if any(front_parts.get(k) for k in ("footer_first", "footer_default", "footer_even")):
            got.append("page-number footers")
        changes.append("copied the venue's " + ", ".join(got)
                       if got else "copied the venue's front-page furniture")
        if front_parts.get("even_odd"):
            changes.append("enabled the template's odd/even (evenAndOddHeaders) page furniture")
        for role in front_parts.get("footer_replaced") or []:
            changes.append(f"replaced the template's {role}-page footer with the plain "
                           f"page-number footer")
    return {"file": str(src), "template": str(template), "ok": bool(text_ok),
            "text_unchanged": bool(text_ok), "changes": changes,
            "styles_copied": copied, "style_refs_remapped": remapped,
            "style_id_collisions": dict(collided),
            "direct_format_removed": stripped, "page_geometry": page_ok,
            "headings_retagged": headings_retagged,
            "front_matter": front_info,
            "template_roles": {k: v for k, v in (roles or {}).items() if k != "headings"},
            "front_parts": {k: v for k, v in (front_parts or {}).items() if k != "copied"}}


_LATEX_DOCUMENTCLASS = b"\\documentclass"


def _latex_has_documentclass(path: Path) -> bool:
    """True when the file contains `\\documentclass`, in bounded memory.

    `validate_latex` used to read the WHOLE .tex twice with `read_text()` just
    to decide whether it is a fragment, so an agent-written 10 GiB .tex
    allocated the whole file twice before any budget applied (F48). Scan a
    bounded head, then one chunk at a time, carrying only the overlap a marker
    split across two reads needs.
    """
    overlap = len(_LATEX_DOCUMENTCLASS) - 1
    with path.open("rb") as fh:
        head = fh.read(8000)
        if _LATEX_DOCUMENTCLASS in head:
            return True
        tail = head[-overlap:] if len(head) >= overlap else head
        while True:
            chunk = fh.read(1 << 20)
            if not chunk:
                return False
            if _LATEX_DOCUMENTCLASS in tail + chunk:
                return True
            tail = chunk[-overlap:]


def _make_scratch_tree_writable(root: Path) -> None:
    """Restore owner write bits on a scratch copy of a read-only package.

    `copytree` copies the source directory's mode onto the scratch root, so a
    0555 source package made the compile scratch read-only and latexmk could
    not write its aux/log/pdf files (F11). Symlinks are never chmodded.
    """
    root = Path(root)
    if root.is_symlink():
        return
    try:
        os.chmod(root, stat.S_IMODE(os.lstat(root).st_mode) | 0o700)
    except OSError:
        pass
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in dirnames:
            p = Path(dirpath) / name
            if p.is_symlink():
                continue
            try:
                os.chmod(p, stat.S_IMODE(p.lstat().st_mode) | 0o700)
            except OSError:
                pass
        for name in filenames:
            p = Path(dirpath) / name
            if p.is_symlink():
                continue
            try:
                os.chmod(p, stat.S_IMODE(p.lstat().st_mode) | 0o600)
            except OSError:
                pass


def validate_latex(path: Path, workdir: Path = None, timeout: int = 300) -> dict:
    """Compile one STANDALONE .tex in a scratch copy of its directory.

    A `.tex` without `\\documentclass` is a FRAGMENT (a `\\input`ed section or a
    generated table): compiling it alone fails on the missing preamble, so it is
    reported SKIP and validated through the document that inputs it -- the main
    file's compile is what proves it.
    """
    try:
        has_documentclass = _latex_has_documentclass(path)
    except OSError as e:
        return {"file": str(path), "kind": "tex", "ok": False,
                "errors": [f"unreadable: {e}"], "detail": str(e)}
    if not has_documentclass:
        return {"file": str(path), "kind": "tex", "ok": None,
                "detail": "fragment (no \\documentclass): validated through the document "
                          "that inputs it"}
    engine = latex_engine()
    if engine is None:
        return {"file": str(path), "kind": "tex", "ok": None,
                "detail": "no TeX engine (latexmk/xelatex/pdflatex) on PATH; "
                          "compilation not verified"}
    name, argv = engine
    scratch = Path(workdir) if workdir else Path(tempfile.mkdtemp(prefix="paper_tex_check_"))
    owns_scratch = workdir is None
    target_dir = None
    try:
        try:
            scratch.mkdir(parents=True, exist_ok=True)
            # ALWAYS compile in a copy this call owns, even when the caller
            # supplied a workdir: the old branch used the existing workdir as
            # the compile root and never copied the source tree, so the engine
            # ran `path.name` in a directory that did not contain it and a valid
            # document was reported as a failed compile (or stale files were
            # compiled instead).
            target_dir = Path(tempfile.mkdtemp(prefix="src_", dir=str(scratch)))
            # A name-based ignore callback (not glob patterns): the tracking
            # token space is open (a1/wsent1/a3/winner1/...), so only the shared
            # `_is_aux_name()` rule can decide what to leave out. The compile
            # copy itself is skipped, so a workdir that IS the document's
            # directory cannot copy the copy into itself.
            #
            # SYMLINKS and other non-regular entries are skipped: `copytree`
            # defaults to `symlinks=False`, so a directory link in the package
            # was DEREFERENCED and its outside target copied into the compile
            # sandbox -- content the package walker refuses for explicitly
            # named inputs and that can make validation read files outside the
            # package boundary (F034). The engine may then fail on a missing
            # `\input`; that is a compile result, not an outside-file leak.
            shutil.copytree(
                path.parent, target_dir, dirs_exist_ok=True,
                ignore=lambda d, names: [
                    n for n in names
                    if n == "work" or _is_aux_name(n)
                    or n.lower() in ("latexmkrc", ".latexmkrc")
                    or (Path(d) == path.parent and n == target_dir.name)
                    or os.path.islink(os.path.join(d, n))
                    or not (os.path.isdir(os.path.join(d, n))
                            or os.path.isfile(os.path.join(d, n)))])
            _make_scratch_tree_writable(target_dir)
            # The shared bounded runner puts latexmk in its OWN session, caps
            # both streams and kills the whole process GROUP on timeout.
            # `subprocess.run(capture_output=True)` allocated every byte the
            # engine printed and left pdflatex children holding the pipe open
            # after the direct child was killed (F035).
            returncode, _stdout, _stderr = _run_text_tool(
                argv + [path.name], timeout, cwd=str(target_dir))
        except (OSError, subprocess.SubprocessError, shutil.Error) as e:
            return {"file": str(path), "kind": "tex", "ok": False, "engine": name,
                    "errors": [f"{type(e).__name__}: {e}"],
                    "detail": "the compile step itself failed"}
        out = (_stdout or "") + (_stderr or "")
        errors = [ln.strip() for ln in out.splitlines() if ln.startswith("!")][:5]
        return {"file": str(path), "kind": "tex", "ok": returncode == 0, "engine": name,
                "errors": errors, "detail": (errors[0] if errors else
                                             ("compiled" if returncode == 0
                                              else f"engine exited {returncode}"))}
    finally:
        # A validation pass over N .tex files must not leak N full project
        # copies. Only the compile copy this call created is removed from an
        # operator-supplied workdir; the workdir itself is not ours to remove.
        if target_dir is not None:
            shutil.rmtree(target_dir, ignore_errors=True)
        if owns_scratch:
            shutil.rmtree(scratch, ignore_errors=True)


_PDF_UNRESOLVED_REF_RE = re.compile(r"(?<![A-Za-z0-9])\?{2,}(?![A-Za-z0-9])")


def _derived_pdf_source(path: Path) -> Path | None:
    """The LaTeX compile root a shipped derived PDF was built from, or None.

    A PDF paired with a sibling `.tex`/`.ltx` of the same stem is a derived
    render: the source compiles while the shipped PDF is what a reader opens.
    """
    for suffix in (".tex", ".ltx"):
        cand = path.with_suffix(suffix)
        if not cand.is_file() or cand.is_symlink():
            continue
        try:
            if _latex_has_documentclass(cand):
                return cand
        except OSError:
            continue
    return None


def validate_pdf(path: Path) -> dict:
    r"""Validate one shipped PDF: signature, structure, text, unresolved refs.

    A TeX package can compile in the validator's scratch copy without its
    shipped derived PDF being the compiled output (a one-pass build renders
    every `\cref` as `??`, and a stale PDF predates its `.tex` source). The
    validator used to accept any package whose `.tex` compiled, so a broken
    PDF shipped into the judged/published package (F10).
    """
    path = Path(path)
    errs = []
    data = _read_pdf_bounded(path)
    if data is None:
        return {"file": str(path), "kind": "pdf", "ok": False,
                "errors": ["not a readable PDF (missing, a symlink/non-regular file, "
                           "or over the read budget)"],
                "detail": "not a readable PDF"}
    if b"%PDF-" not in data[:1024]:
        errs.append("missing %PDF- signature")
    if b"%%EOF" not in data[-4096:]:
        errs.append("missing %%EOF marker (truncated PDF)")
    source = _derived_pdf_source(path)
    derived = source is not None
    detail = "signature ok"
    if derived:
        try:
            if path.stat().st_mtime + 1.0 < source.stat().st_mtime:
                errs.append(f"stale derived PDF: {path.name} predates its source "
                            f"{source.name}")
        except OSError:
            pass
    pages = None
    pdfinfo = shutil.which("pdfinfo")
    if pdfinfo:
        try:
            _rc, out, _err = _run_text_tool([pdfinfo, str(path)], 60)
            m = re.search(r"^Pages:\s*(\d+)", out or "", re.M)
            if m:
                pages = int(m.group(1))
                if pages < 1:
                    errs.append("the PDF has zero pages")
        except (OSError, subprocess.SubprocessError):
            pass
    exe = shutil.which("pdftotext")
    if not exe:
        if errs:
            return {"file": str(path), "kind": "pdf", "ok": False, "errors": errs,
                    "detail": errs[0], "pages": pages}
        return {"file": str(path), "kind": "pdf", "ok": None, "errors": [],
                "detail": "pdftotext is not available: the text layer and "
                          "unresolved-reference check were not verified",
                "pages": pages}
    try:
        rc, out, _err = _run_text_tool([exe, "-layout", str(path), "-"], 60)
    except (OSError, subprocess.SubprocessError) as e:
        errs.append(f"pdftotext could not read the PDF ({type(e).__name__})")
        out, rc = "", 1
    if rc != 0:
        errs.append(f"pdftotext failed to read the PDF (rc={rc})")
    else:
        text = out or ""
        markers = _PDF_UNRESOLVED_REF_RE.findall(text)
        if markers:
            uniq = sorted(set(markers), key=lambda x: (-len(x), x))
            errs.append("unresolved reference marker(s) in the rendered text: "
                        + ", ".join(repr(m) for m in uniq[:4])
                        + (" ..." if len(uniq) > 4 else ""))
        elif derived and not text.strip():
            errs.append("the derived PDF carries no extractable text")
    if not errs:
        detail = "validated" + (f" ({pages} page(s))" if pages is not None else "")
    return {"file": str(path), "kind": "pdf", "ok": not errs, "errors": errs,
            "detail": errs[0] if errs else detail, "pages": pages}


def validate_paths(paths: list, json_out: Path = None, timeout: int = 300) -> dict:
    """Validate every DOCX (XML/schema), .tex (compile) and derived PDF under `paths`."""
    files = []
    unreadable = []
    input_dirs = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            input_dirs.append(p)
            rel_of = lambda q: (q.relative_to(p).parts[:-1]
                                if q.is_relative_to(p) else q.parts[:-1])
            # The SAME corpus definition `scan_paths` uses: stage scratch under
            # `work/` is not a deliverable, so a malformed scratch DOCX there
            # must not fail a package whose real deliverables are valid. The
            # old two-branch walk filtered evidence but not work/.
            files += [q for q in docx_files_under(p)
                      if not q.name.startswith("~$") and not _is_aux_name(q.name)
                      and not any(part == "work" for part in rel_of(q))
                      and not any(is_evidence_part(part) for part in rel_of(q))]
            files += [q for q in sorted(p.rglob("*"))
                      if q.is_file() and not q.is_symlink()
                      and q.suffix.lower() in (".tex", ".ltx")
                      if not any(part == "work" for part in rel_of(q))
                      if not any(is_evidence_part(part) for part in rel_of(q))
                      # A difference-tracking copy (a latexdiff file, or the
                      # commented-out logging fallback) is not a document of the
                      # package: compiling it would report the AUXILIARY as a
                      # failed deliverable (a fragment's copy has no preamble).
                      and not _is_aux_name(q.name)]
            # A shipped derived PDF is validated with its TeX source (F10).
            files += [q for q in sorted(p.rglob("*"))
                      if q.is_file() and not q.is_symlink()
                      and q.suffix.lower() == ".pdf"
                      if not any(part == "work" for part in rel_of(q))
                      if not any(is_evidence_part(part) for part in rel_of(q))
                      if not _is_aux_name(q.name)
                      and _derived_pdf_source(q) is not None]
        elif not p.is_symlink() and p.is_file():
            files.append(p)
        elif p.exists():
            # An explicitly named FIFO/socket/device/symlink is not a document:
            # opening it wedged the validator, and reporting nothing read it as
            # a success. It is an input error the caller sees as a failure.
            unreadable.append(p)
    results = [{"file": str(p), "kind": (p.suffix.lower().lstrip(".") or "file")[:4],
                "ok": False,
                "errors": [_input_file_problem(p) or "not a regular file"],
                "detail": "not a document this validator can check"}
               for p in unreadable]
    for p in files:
        if p.suffix.lower() == ".docx":
            results.append(validate_docx_parts(p))
        elif p.suffix.lower() in (".tex", ".ltx"):
            results.append(validate_latex(p, timeout=timeout))
        elif p.suffix.lower() == ".pdf":
            results.append(validate_pdf(p))
        else:
            # An explicitly named file of an unsupported type is not a
            # zero-file success: report it as a failure, the false-clean the
            # `_missing_paths` check exists to prevent.
            results.append({
                "file": str(p), "kind": (p.suffix.lower().lstrip(".") or "file")[:4],
                "ok": False,
                "errors": [f"unsupported document type {p.suffix or '(none)'}; "
                           f"expected .docx, .tex, .ltx or .pdf"],
                "detail": "not a document this validator can check"})
    bad = [r for r in results if r["ok"] is False]
    passed = [r for r in results if r["ok"] is True]
    # A SKIP (ok=None) is legitimate only beside at least one document that
    # WAS checked: a non-empty run where nothing compiled/validated is the
    # false-clean the zero-file branch already refuses.
    report = {"files": len(results), "failed": len(bad), "passed": len(passed),
              "skipped": len(results) - len(bad) - len(passed),
              # A run that checked NOTHING is not a pass, even though it has no
              # failures: `not results` used to make ok True for an empty
              # directory, the "0 files, 0 failures" false-clean.
              "results": results, "ok": (not bad) and bool(passed)}
    if json_out:
        # A report path that RESOLVES to a validated input document used to be
        # replaced by the report (write_json's atomic replace) while the command
        # exited 0. The caller turns `json_error` into exit 2, never a success.
        problem = _output_path_problem(json_out,
                                       [Path(r["file"]) for r in results],
                                       protected_dirs=input_dirs)
        if problem:
            report["json_error"] = problem
        else:
            try:
                write_json(json_out, report)
            except OSError as exc:
                # The parent can be a regular file, or the tree unwritable: a
                # report-write failure is the documented diagnosed error (exit
                # 2 via `json_error`), not an unhandled traceback (F27).
                report["json_error"] = f"{type(exc).__name__}: {exc}"
    return report


def _is_aux_name(name: str) -> bool:
    """A difference-tracking auxiliary (see AUX_FILES_RULE in paper_refine_pipeline.py).

    The rule has to match THE PIPELINE'S (`TRACKING_AUX_NAME_RE`): the scanner
    and the corpus builder must agree on which files are submission content, or
    a scan of a package reports rows on files the pipeline itself wrote. The
    name is `<anything>.tracking-<token>.<ext>` (or `.logging-<token>.<ext>` for
    the fallback log), where <token> names the baseline: `original`, a version
    id (`a1`, `wsent1`, ...) or a published round winner (`winner1`, ...). The
    extension set covers the `.docx`/`.tex`/`.bib` copies AND the compiled
    `.pdf` of a tracking `.tex` compile root.
    """
    low = name.lower()
    return re.search(r"\.(?:tracking|logging)-(?:original|winner[0-9]+|a[0-9]+r?|i[0-9]+|w(?:struct|sent)[0-9]+)"
                     r"\.(?:docx|tex|bib|pdf)$", low) is not None


# --------------------------------------------------------------------------
# PDF ARTIFACT SANITY (rules FMT-PDF1..FMT-PDF7).
#
# A submission package ships PDFs that must OPEN and SHOW their content outside
# the author's own machine. Two shapes pass every existing check because they
# are valid PDFs with a valid page:
#   * an Adobe LiveCycle/XFA FORM: the page is a JavaScript shell, so a reader
#     that is not Adobe Acrobat (a journal's converter, a browser view, the
#     submission system's text extractor) renders "Please wait..." and nothing
#     else. A "reporting summary filled.pdf" can therefore be COMPLETELY blank
#     while being 1.6 MB of XFA template.
#   * a PDF whose XFA dataset exists but carries no value: the form was never
#     filled in (or the fill was never saved into the dataset).
# Both are reported as high findings (the pipeline must not certify a package
# whose required form is blank), and the check degrades to the raw byte scan
# when `pdfinfo` is unavailable.
# --------------------------------------------------------------------------

PDF_PLACEHOLDER_RE = re.compile(
    r"(?is)if this message is not eventually replaced by the proper contents")
PDF_PLACEHOLDER_BYTES_RE = re.compile(
    rb"(?is)if this message is not eventually replaced by the proper contents")
# The XFA shell renders "Please wait..." (the ellipsis is part of the
# placeholder). Without it the pattern matched the ordinary English phrase in
# any sentence -- "Please wait for the reviewer assignment..." -- and a healthy
# one-page letter was reported FMT-PDF1 at high severity.
PDF_PLACEHOLDER_STRONG_RE = re.compile(r"(?is)please\s+wait\s*(?:\.{2,3}|\u2026)")


def _pdfinfo_form(path: Path) -> str:
    """The raw `Form:` value pdfinfo prints ("" when pdfinfo is absent/unreadable).

    `pdfinfo` prints "Form: none" for an ordinary PDF and the form TECHNOLOGY
    (XFA/LiveCycle/AcroForm) for a form, and the two must stay distinguishable:
    a caller that asks "is this (or may it be) a form?" tests for the empty
    string (pdfinfo could not tell) and for "none" (pdfinfo proved there is no
    form) separately, exactly as `pdf_artifact_rows` does.
    """
    exe = shutil.which("pdfinfo")
    if not exe:
        return ""
    try:
        _rc, out, _err = _run_text_tool([exe, str(path)], 60)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in (out or "").splitlines():
        if line.lower().startswith("form:"):
            value = line.split(":", 1)[1].strip()
            return value
    return ""


def _pdf_balanced_dict_end(data: bytes, start: int):
    """Index just after the `>>` matching the dict at `start`, or None."""
    if not data.startswith(b"<<", start):
        return None
    depth = 0
    i = start
    while i < len(data) - 1:
        pair = data[i:i + 2]
        if pair == b"<<":
            depth += 1
            i += 2
            continue
        if pair == b">>":
            depth -= 1
            i += 2
            if depth == 0:
                return i
            continue
        ch = data[i]
        if ch == 0x25:  # comment
            nl = data.find(b"\n", i)
            i = len(data) if nl < 0 else nl + 1
            continue
        if ch == 0x28:  # literal string
            p_depth = 1
            i += 1
            while i < len(data) and p_depth:
                c = data[i]
                if c == 0x5C:
                    i += 2
                    continue
                if c == 0x28:
                    p_depth += 1
                elif c == 0x29:
                    p_depth -= 1
                i += 1
            continue
        if ch == 0x3C:  # hex string
            gt = data.find(b">", i + 1)
            i = len(data) if gt < 0 else gt + 1
            continue
        i += 1
    return None


def _pdf_stream_dict_at(data: bytes, stream_start: int):
    """The `<<...>>` dictionary immediately before a `stream` keyword, or None."""
    pos = stream_start
    while True:
        pos = data.rfind(b"<<", 0, pos)
        if pos < 0:
            return None
        end = _pdf_balanced_dict_end(data, pos)
        if end is not None and end <= stream_start \
                and not data[end:stream_start].strip():
            return data[pos:end]
        if pos == 0:
            return None


def _pdf_object_table(data: bytes) -> dict:
    """{object number: raw body} for every object, scalar/name included."""
    return {num: data[start:end] for num, start, end in _pdf_object_body_spans(data)}

def _pdf_dict_indirect_ref(dict_bytes, key: bytes):
    """The object number of a dictionary value written as `N G R`, or None."""
    if not dict_bytes: return None
    m = re.search(rb"/" + re.escape(key) + rb"(?=[\s/<\[])", dict_bytes)
    if not m: return None
    i = m.end()
    while i < len(dict_bytes) and dict_bytes[i:i + 1] in b"\x00\t\n\x0c\r ": i += 1
    rm = re.match(rb"(\d+)\s+(\d+)\s+R\b", dict_bytes[i:])
    return _pdf_small_int(rm.group(1)) if rm else None


def _pdf_dict_int(dict_bytes, key: bytes, objects=None):
    if not dict_bytes: return None
    ref = _pdf_dict_indirect_ref(dict_bytes, key)
    if ref is not None:
        body = objects.get(ref) if objects else None
        return _pdf_small_int(bytes(body).strip()) if body is not None else None
    m = re.search(rb"/" + re.escape(key) + rb"\s+(\d+)(?!\s+\d+\s+R)", dict_bytes)
    return _pdf_small_int(m.group(1)) if m else None


def _pdf_dict_value_span(dict_bytes, key: bytes):
    """(start, end) of a dictionary value token, or None."""
    if not dict_bytes: return None
    m = re.search(rb"/" + re.escape(key) + rb"(?=[\s/<\[])", dict_bytes)
    if not m: return None
    i = m.end()
    while i < len(dict_bytes) and dict_bytes[i:i + 1] in b"\x00\t\n\f\r ": i += 1
    if i >= len(dict_bytes): return None
    if dict_bytes.startswith(b"<<", i):
        end = _pdf_balanced_dict_end(dict_bytes, i)
        return (i, end) if end is not None else None
    if dict_bytes[i:i + 1] == b"[":
        depth = 0
        k = i
        while k < len(dict_bytes):
            ch = dict_bytes[k:k + 1]
            if ch == b"[": depth += 1
            elif ch == b"]":
                depth -= 1
                if depth == 0: return (i, k + 1)
            elif ch in (b"(", b"<"):
                # Skip strings/dicts inside an array conservatively.
                if ch == b"(":
                    pd = 1
                    k += 1
                    while k < len(dict_bytes) and pd:
                        if dict_bytes[k:k + 1] == b"\\":
                            k += 2
                            continue
                        if dict_bytes[k:k + 1] == b"(": pd += 1
                        elif dict_bytes[k:k + 1] == b")": pd -= 1
                        k += 1
                    continue
                end = _pdf_balanced_dict_end(dict_bytes, k)
                if end is not None: k = end
                else: k += 1
                continue
            k += 1
        return None
    m2 = re.match(rb"/[^\s/<>\[\]()%]+", dict_bytes[i:])
    if m2: return (i, i + m2.end())
    m3 = re.match(rb"(?:\d+\.\d*|\.\d+|\d+|true|false|null)", dict_bytes[i:])
    if m3: return (i, i + m3.end())
    return None


def _pdf_filter_names_token(token, objects=None):
    token = bytes(token or b"").strip()
    if token.startswith(b"["):
        inner, names, i = token[1:-1], [], 0
        while i < len(inner):
            while i < len(inner) and inner[i:i + 1] in b"\x00\t\n\x0c\r ,": i += 1
            if i >= len(inner): break
            if inner[i:i + 1] == b"/":
                m = re.match(rb"/([^\s/<>\[\]()%]+)", inner[i:])
                if not m: break
                names.append(m.group(1).decode("latin-1"))
                i += m.end()
                continue
            rm = re.match(rb"(\d+)\s+(\d+)\s+R\b", inner[i:])
            if rm and objects:
                ref = _pdf_small_int(rm.group(1))
                body = objects.get(ref) if ref is not None else None
                if body is not None: names.extend(_pdf_filter_names_token(body, objects))
                i += rm.end()
                continue
            i += 1
        return names
    if token.startswith(b"/"):
        m = re.match(rb"/([^\s/<>\[\]()%]+)", token)
        return [m.group(1).decode("latin-1")] if m else []
    return []


def _pdf_stream_filters(dict_bytes, objects=None):
    ref = _pdf_dict_indirect_ref(dict_bytes, b"Filter")
    if ref is not None:
        body = objects.get(ref) if objects else None
        return _pdf_filter_names_token(body, objects) if body is not None else []
    span = _pdf_dict_value_span(dict_bytes, b"Filter")
    if span is None: return []
    return _pdf_filter_names_token(dict_bytes[span[0]:span[1]].strip(), objects)


def _pdf_stream_parms(dict_bytes, filter_count: int, objects=None):
    ref = _pdf_dict_indirect_ref(dict_bytes, b"DecodeParms")
    if ref is not None:
        body = objects.get(ref) if objects else None
        if body is None: return [None] * filter_count
        token = bytes(body).strip()
    else:
        span = _pdf_dict_value_span(dict_bytes, b"DecodeParms")
        if span is None: return [None] * filter_count
        token = dict_bytes[span[0]:span[1]].strip()
    items = []
    if token.startswith(b"["):
        inner = token[1:-1]
        i = 0
        while i < len(inner):
            while i < len(inner) and inner[i:i + 1] in b"\x00\t\n\f\r ,": i += 1
            if i >= len(inner): break
            if inner.startswith(b"<<", i):
                if (end := _pdf_balanced_dict_end(inner, i)) is None: break
                items.append(inner[i:end]); i = end
            elif inner.startswith(b"null", i):
                items.append(None); i += 4
            else:
                rm = re.match(rb"(\d+)\s+(\d+)\s+R\b", inner[i:])
                if rm:
                    ref2 = _pdf_small_int(rm.group(1))
                    body2 = objects.get(ref2) if objects and ref2 is not None else None
                    tok2 = bytes(body2).strip() if body2 is not None else b""
                    items.append(tok2 if tok2.startswith(b"<<") else None)
                    i += rm.end(); continue
                m = re.match(rb"/[^\s/<>\[\]()%]+", inner[i:])
                if not m: break
                items.append(m.group(0)); i += m.end()
    elif token.startswith(b"<<"): items = [token]
    else: items = [None]
    while len(items) < filter_count: items.append(None)
    return items[:filter_count]


def _pdf_parms_dict(parm, objects=None):
    if isinstance(parm, dict): return parm
    if not isinstance(parm, bytes) or not parm.strip().startswith(b"<<"): return None
    out = {}
    for key, name in ((b"Predictor", "/Predictor"), (b"Colors", "/Colors"),
                      (b"BitsPerComponent", "/BitsPerComponent"),
                      (b"Columns", "/Columns")):
        value = _pdf_dict_int(parm, key, objects)
        if value is not None: out[name] = value
    return out or None


def _pdf_apply_predictor(data: bytes, parms):
    if not isinstance(parms, dict):
        return data
    predictor = int(parms.get("/Predictor", 1) or 1)
    if predictor == 1:
        return data
    colors = int(parms.get("/Colors", 1) or 1)
    bits = int(parms.get("/BitsPerComponent", 8) or 8)
    columns = int(parms.get("/Columns", 1) or 1)
    if bits <= 0 or colors <= 0 or columns <= 0:
        raise ValueError("invalid predictor parameters")
    row_len = (columns * colors * bits + 7) // 8
    if predictor == 2:
        if len(data) % row_len:
            raise ValueError("TIFF-predictor stream has a partial row")
        rows = len(data) // row_len
        sample_count = columns * colors
        mask = (1 << bits) - 1
        if bits == 8:
            out = bytearray(data)
            for r in range(rows):
                base = r * row_len
                for i in range(colors, row_len):
                    out[base + i] = (out[base + i] + out[base + i - colors]) & 0xFF
            return bytes(out)
        out = bytearray()
        if bits % 8 == 0:
            sample_bytes = bits // 8
            for r in range(rows):
                row = data[r * row_len:(r + 1) * row_len]
                vals = [int.from_bytes(row[i * sample_bytes:(i + 1) * sample_bytes],
                                       "big") for i in range(sample_count)]
                for i in range(colors, sample_count):
                    vals[i] = (vals[i] + vals[i - colors]) & mask
                out += b"".join(v.to_bytes(sample_bytes, "big") for v in vals)
            return bytes(out)
        total_bits = row_len * 8
        pad_bits = total_bits - sample_count * bits
        if pad_bits < 0:
            raise ValueError("TIFF-predictor row is too short")
        for r in range(rows):
            row = data[r * row_len:(r + 1) * row_len]
            row_bits = int.from_bytes(row, "big")
            vals = []
            shift = total_bits - bits
            for _ in range(sample_count):
                vals.append((row_bits >> shift) & mask)
                shift -= bits
            for i in range(colors, sample_count):
                vals[i] = (vals[i] + vals[i - colors]) & mask
            packed = 0
            for value in vals:
                packed = (packed << bits) | value
            if pad_bits:
                packed = (packed << pad_bits) | (row_bits & ((1 << pad_bits) - 1))
            out += packed.to_bytes(row_len, "big")
        return bytes(out)
    if predictor < 10 or predictor > 15:
        raise ValueError(f"unsupported PDF predictor {predictor}")
    bpp = max(1, (colors * bits + 7) // 8)
    stride = row_len + 1
    if len(data) % stride:
        raise ValueError("PNG-predictor stream has a partial row")
    out = bytearray()
    previous = bytearray(row_len)
    for r in range(0, len(data), stride):
        filt = data[r]
        row = bytearray(data[r + 1:r + 1 + row_len])
        if filt == 0:
            pass
        elif filt == 1:
            for i in range(bpp, row_len):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(row_len):
                row[i] = (row[i] + previous[i]) & 0xFF
        elif filt == 3:
            for i in range(row_len):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + previous[i]) // 2)) & 0xFF
        elif filt == 4:
            for i in range(row_len):
                left = row[i - bpp] if i >= bpp else 0
                above = previous[i]
                upper_left = previous[i - bpp] if i >= bpp else 0
                p = left + above - upper_left
                pa, pb, pc = abs(p - left), abs(p - above), abs(p - upper_left)
                pred = left if (pa <= pb and pa <= pc) else (above if pb <= pc else upper_left)
                row[i] = (row[i] + pred) & 0xFF
        else:
            raise ValueError(f"unsupported PNG predictor filter {filt}")
        out += row
        previous = row
    return bytes(out)


def _pdf_decode_stream(raw: bytes, dict_bytes, objects=None):
    """Decode one PDF stream through its /Filter and /DecodeParms."""
    if dict_bytes is None:
        try:
            dec = _inflate_bounded(raw)
            return dec if dec is not None else None
        except zlib.error:
            return raw
    filters = _pdf_stream_filters(dict_bytes, objects)
    if not filters:
        # A stream dictionary that carries no /Filter is uncompressed per spec,
        # but some producers (and the historical fixtures) zlib-compress the
        # XFA packet without declaring it. Keep the old inflate-then-raw
        # fallback for both shapes.
        try:
            dec = _inflate_bounded(raw)
            if dec is not None:
                return dec
        except zlib.error:
            pass
        return raw
    parms = _pdf_stream_parms(dict_bytes, len(filters), objects)
    data = raw
    for i, name in enumerate(filters):
        short = name.lstrip("/")
        if short in ("FlateDecode", "Fl"):
            try:
                inflated = _inflate_bounded(data)
            except zlib.error:
                return None
            if inflated is None:
                return None
            data = _pdf_apply_predictor(inflated,
                                        _pdf_parms_dict(parms[i], objects))
        elif short in ("ASCIIHexDecode", "AHx"):
            body = data.split(b">", 1)[0]
            body = b"".join(body.split())
            if len(body) % 2:
                body += b"0"
            try:
                data = bytes.fromhex(body.decode("ascii"))
            except (ValueError, UnicodeDecodeError):
                return None
        elif short in ("ASCII85Decode", "A85"):
            body = data.strip()
            if body.startswith(b"<~"):
                body = body[2:]
            if body.endswith(b"~>"):
                body = body[:-2]
            try:
                data = base64.a85decode(body)
            except Exception:                                        # noqa: BLE001
                return None
        elif short in ("RunLengthDecode", "RL"):
            out = bytearray()
            i = 0
            while i < len(data):
                n = data[i]
                i += 1
                if n == 128:
                    break
                if n < 128:
                    chunk = data[i:i + n + 1]
                    if len(out) + len(chunk) > MAX_PDF_PART_BYTES:
                        return None
                    out += chunk
                    i += n + 1
                elif i < len(data):
                    count = 257 - n
                    if len(out) + count > MAX_PDF_PART_BYTES:
                        return None
                    out += bytes([data[i]]) * count
                    i += 1
            data = bytes(out)
        else:
            return None
    return data


def _pdf_stream_raw(data: bytes, start: int, dict_bytes, objects=None):
    """The raw bytes of a stream starting after its `stream` keyword."""
    length = _pdf_dict_int(dict_bytes, b"Length", objects)
    if length is not None and start + length <= len(data):
        return data[start:start + length]
    end = data.find(b"endstream", start)
    if end < 0:
        return None
    raw = data[start:end]
    if raw.endswith(b"\r\n"):
        raw = raw[:-2]
    elif raw.endswith(b"\r") or raw.endswith(b"\n"):
        raw = raw[:-1]
    return raw


def _pdf_decoded_streams(data: bytes):
    """Yield (stream_start, decoded bytes) for every decodable PDF stream."""
    objects = _pdf_object_table(data)
    for m in re.finditer(rb"(?<!end)stream(?:\r\n|\r|\n)", data):
        dict_bytes = _pdf_stream_dict_at(data, m.start())
        raw = _pdf_stream_raw(data, m.end(), dict_bytes, objects)
        if raw is None:
            continue
        try:
            dec = _pdf_decode_stream(raw, dict_bytes, objects)
        except Exception:                                            # noqa: BLE001
            dec = None
        if dec is None:
            continue
        yield m.end(), dec


def _xfa_dataset_packet_records(data: bytes) -> list:
    records = []
    spans = _pdf_object_body_spans(data)
    for start, dec in _pdf_decoded_streams(data):
        if b"xfa:datasets" in dec:
            object_num = None
            for num, bstart, bend in spans:
                if bstart <= start <= bend:
                    object_num = num
                    break
            records.append({"offset": start, "text": dec.decode("utf-8", "replace"),
                            "object": object_num})
    return records


def _xfa_dataset_packets(data: bytes) -> list:
    """Every decompressed `xfa:datasets` packet in a PDF, as (offset, text).

    A LiveCycle form saved more than once carries SEVERAL dataset packets: the
    original template's empty one and the current filled one (an incremental
    update appends the newer). The scan returns all of them, and the caller
    treats the form as filled when ANY packet carries an answer -- the older
    "the first packet decides" reading is how a genuinely filled Reporting
    Summary was reported as UNFILLED by both the round-1 review and the
    publish-time scanner.
    """
    return [(rec["offset"], rec["text"]) for rec in _xfa_dataset_packet_records(data)]


# XFA answers serialize with whitespace before the closing bracket
# (`<author\n>Xuegong Zhang</author\n>`), which is why the old
# `<tag>value</tag>` pattern counted ZERO answers on a filled form.
# The value class is deliberately unbounded: `[^<>]` cannot cross a tag
# boundary, so the match is confined to one text node and there is nothing to
# backtrack over. The old `{1,400}` cap made a LONGER answer invisible -- a
# filled form whose answer ran past 400 characters counted as UNFILLED
# (FMT-PDF2) and `xfa_export_text` (which promises "every answer") dropped it.
XFA_LEAF_RE = re.compile(
    r"<(?:[A-Za-z_][\w.\-]*:)?([A-Za-z_][\w.\-]*)"
    r"(?:\s(?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)?>\s*([^<>]*?)\s*"
    r"</(?:[A-Za-z_][\w.\-]*:)?\1\s*>")
_XML_ENTITY_RE = re.compile(r"&(#x[0-9A-Fa-f]+|#[0-9]+|amp|lt|gt|quot|apos);")


def _xfa_unescape(text: str) -> str:
    def _repl(m):
        token = m.group(1)
        if token.startswith("#x"):
            code = int(token[2:], 16)
        elif token.startswith("#"):
            code = int(token[1:])
        else:
            return {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}[token]
        try:
            return chr(code)
        except ValueError:
            return m.group(0)
    return _XML_ENTITY_RE.sub(_repl, text)


def _xfa_leaf_values(text: str):
    """Yield (local field name, decoded answer) for every text-only leaf."""
    for em in XFA_LEAF_RE.finditer(text):
        yield em.group(1), _xfa_unescape(em.group(2).strip())

# A package PDF is scanned (not trusted) input. Reading it whole with no cap
# let a 10 GiB/sparse/FIFO PDF exhaust memory in the formatter (the 2026-10-28
# audit's F39). The DOCX readers already have a per-part budget; this is the
# PDF-side equivalent.
MAX_PDF_BYTES = 64 * 1024 * 1024
# The compressed-size cap above does not bound a DECOMPRESSED PDF stream: a
# tiny zlib bomb expands to gigabytes. Every stream read below goes through
# this bounded inflater, which returns None once the output would exceed the
# per-part budget.
MAX_PDF_PART_BYTES = 64 * 1024 * 1024


def _inflate_bounded(raw: bytes, limit: int = MAX_PDF_PART_BYTES):
    """zlib-decompress `raw`, returning None when the result exceeds `limit`.

    Raises `zlib.error` for a non-zlib stream, exactly like `zlib.decompress`,
    so callers keep their "uncompressed stream" fallback.
    """
    d = zlib.decompressobj()
    out = d.decompress(raw, limit + 1)
    if len(out) > limit:
        return None
    try:
        out += d.flush()
    except zlib.error:
        raise
    if len(out) > limit:
        return None
    return out


def _read_pdf_bounded(path: Path):
    """The PDF's bytes, or None for an unreadable/symlinked/over-budget file.

    The check-and-reopen version tested `is_symlink()`/`st_size` by NAME and
    then called `read_bytes()` by name: a swap between the two followed a
    planted link or allocated an oversized file (F190). Open once with
    O_NOFOLLOW, fstat THAT descriptor, and read it under the same cap.
    """
    p = Path(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(p, flags)
    except OSError:
        return None
    try:
        try:
            st = os.fstat(fd)
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_PDF_BYTES:
            return None
        chunks, total = [], 0
        while total <= MAX_PDF_BYTES:
            block = os.read(fd, min(1 << 20, MAX_PDF_BYTES + 1 - total))
            if not block:
                break
            chunks.append(block)
            total += len(block)
        if total > MAX_PDF_BYTES:
            return None
        return b"".join(chunks)
    except OSError:
        return None
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _xfa_dataset_report(path: Path):
    """(is_xfa, non_empty_values, is_livecycle_shell) for a PDF's XFA dataset.

    `is_livecycle_shell` is True when the PDF's own rendered text is the Adobe
    placeholder, i.e. the document is a FORM DEFINITION, not a document.
    `non_empty_values` counts the answer leaves of EVERY dataset packet; an
    XFA form with no dataset packet at all returns -1 (unverifiable), which
    never produces the "unfilled" finding.
    """
    data = _read_pdf_bounded(path)
    if data is None:
        return (False, -1, False)
    form_line = _pdfinfo_form(Path(path))
    # The byte test requires the AcroForm/XFA object structure, not the bare
    # string: a normal compiled PDF can contain "/XFA" inside its own text.
    is_xfa = ("xfa" in form_line.lower()
              or (b"AcroForm" in data and re.search(rb"/XFA[\s/\[]", data) is not None))
    is_shell = bool(PDF_PLACEHOLDER_RE.search(data.decode("latin-1", "replace")))
    packets = _xfa_dataset_packets(data) if is_xfa else []
    non_empty = -1 if is_xfa and not packets else 0
    for _off, text in packets:
        for _name, value in _xfa_leaf_values(text):
            if value.strip():
                non_empty += 1
    if not is_shell:
        for _start, dec in _pdf_decoded_streams(data):
            if PDF_PLACEHOLDER_BYTES_RE.search(dec):
                # The placeholder lives in a COMPRESSED stream: the shell is
                # real even when pdftotext cannot render the page.
                is_shell = True
                break
    return (is_xfa, non_empty, is_shell)


def _pdf_small_int(token, max_digits: int = 18):
    """A small non-negative integer from a PDF token, or None.

    `int()` on a digit string longer than CPython's 4300-digit limit raises
    ValueError, and a non-numeric header token does too; both aborted xfa-export
    with a traceback on a malformed object stream (F79).
    """
    if token is None:
        return None
    raw = token if isinstance(token, bytes) else str(token).encode("ascii", "ignore")
    raw = raw.strip()
    if not re.fullmatch(rb"\d{1," + str(int(max_digits)).encode() + rb"}", raw):
        return None
    return int(raw)


def _pdf_object_end(data: bytes, start: int) -> int:
    """Index of the `endobj` ending the object whose body begins at `start`."""
    stream_match = re.search(rb"(?<!end)stream(?:\r\n|\r|\n)", data[start:])
    first_end = data.find(b"endobj", start)
    if stream_match is not None:
        stream_kw = start + stream_match.start()
        if first_end < 0 or stream_kw < first_end:
            dict_bytes = _pdf_stream_dict_at(data, stream_kw)
            raw_start = start + stream_match.end()
            raw = _pdf_stream_raw(data, raw_start, dict_bytes)
            scan_from = raw_start + (len(raw) if raw is not None else 0)
            end = data.find(b"endobj", scan_from)
            return end if end >= 0 else len(data)
    return first_end if first_end >= 0 else len(data)


def _pdf_object_body_spans(data: bytes) -> list:
    spans = []
    cursor = 0
    while cursor < len(data):
        m = re.search(rb"(\d+)\s+0\s+obj\b", data[cursor:])
        if not m:
            break
        if len(m.group(1)) > 18:
            cursor += m.end()
            continue
        num = int(m.group(1))
        start = cursor + m.end()
        end = _pdf_object_end(data, start)
        spans.append((num, start, end))
        cursor = end + 6 if end < len(data) else len(data)
    return spans


def _pdf_object_bodies(data: bytes) -> dict:
    """{object number: raw body} for a PDF, object streams expanded.

    The one thing `_xfa_dataset_packets` cannot see: WHICH packet the form
    actually reads. The AcroForm's `/XFA` array names it by object number, and on
    a form saved more than once those numbers live inside an object stream
    (`/ObjStm`) -- so the array has to be read from the DECOMPRESSED objects, not
    from the raw bytes. Text-level reading served the earlier rounds; it is what
    made a form's live dataset unidentifiable (2026-10-15).
    """
    objs: dict = {}
    raw_objects = _pdf_object_table(data)
    for num, body in raw_objects.items():
        stripped = body.lstrip(b"\r\n \t")
        if not stripped.startswith(b"<<") and b"stream" not in body[:200]:
            continue
        if stripped.startswith(b"<<") and b"stream" not in body:
            close = stripped.find(b">>")
            if close < 0:
                continue
        objs[num] = body
    for num in list(objs):
        body = objs[num]
        if b"/ObjStm" not in body[:400]:
            continue
        dec = _obj_stream_text(body, objects={**raw_objects, **objs})
        if dec is None:
            continue
        fm = re.search(rb"/First\s+(\d+)", body)
        nm = re.search(rb"/N\s+(\d+)", body)
        if not (fm and nm):
            continue
        first = _pdf_small_int(fm.group(1))
        count = _pdf_small_int(nm.group(1))
        if first is None or count is None:
            continue
        hdr = dec[:first].split()
        count = min(count, len(hdr) // 2)
        for i in range(count):
            onum = _pdf_small_int(hdr[2 * i])
            off = _pdf_small_int(hdr[2 * i + 1])
            if onum is None or off is None:
                break
            nxt = (_pdf_small_int(hdr[2 * i + 3]) if 2 * i + 3 < len(hdr)
                   else len(dec) - first)
            if nxt is None:
                break
            # LAST definition wins: an incremental update appends the newer
            # objects, and a PDF reader resolves an object number to its LATEST
            # definition. `setdefault` kept the first, i.e. the stale XFA packet
            # array -- which is how this helper first read a filled form's live
            # dataset as the empty duplicate (2026-10-15).
            objs[onum] = dec[first + off:first + nxt]
    return objs


def _obj_stream_text(body: bytes, objects=None):
    """The decompressed (or plain) stream of one object body, or None."""
    sm = re.search(rb"(?<!end)stream(?:\r\n|\r|\n)", body)
    if not sm:
        return None
    dict_bytes = _pdf_stream_dict_at(body, sm.start())
    raw = _pdf_stream_raw(body, sm.end(), dict_bytes, objects)
    if raw is None:
        return None
    try:
        return _pdf_decode_stream(raw, dict_bytes, objects)
    except Exception:                                                # noqa: BLE001
        return None


def xfa_live_packets(path: Path) -> dict:
    """Which XFA packets the AcroForm READS, and what each one carries.

    Returns {"resolved", "packets": {name: (object number, non-empty leaves,
    text)}, "live_datasets": [names], "all_datasets": <count of dataset packets
    in the file>}. `resolved` is False when the /XFA array cannot be read (an
    older reader's guess is then the best available), and the 2026-10-15
    Audit's question -- "is the empty copy the one the form uses, or a stale
    duplicate?" -- is answered by the /XFA array itself, never by packet order.
    """
    out = {"resolved": False, "packets": {}, "live_datasets": [], "all_datasets": 0}
    data = _read_pdf_bounded(path)
    if data is None:
        return out
    objs = _pdf_object_bodies(data)
    resolve = {**_pdf_object_table(data), **objs}
    out["all_datasets"] = len(_xfa_dataset_packets(data))
    body = None
    root_match = list(re.finditer(rb"/Root\s+(\d+)\s+0\s+R", data))
    if root_match:
        root_num = _pdf_small_int(root_match[-1].group(1))
        catalog = objs.get(root_num) if root_num is not None else None
        if catalog is not None:
            acro_match = re.search(rb"/AcroForm\s+(\d+)\s+0\s+R", catalog)
            if acro_match:
                acro_num = _pdf_small_int(acro_match.group(1))
                candidate = objs.get(acro_num) if acro_num is not None else None
                if candidate is not None and re.search(rb"/XFA[\s/\[]", candidate):
                    body = candidate
            else:
                direct = re.search(rb"/AcroForm\s*(<<.*?>>)", catalog, re.S)
                if direct and re.search(rb"/XFA[\s/\[]", direct.group(1)):
                    body = direct.group(1)
    if body is None:
        acro = [(num, body) for num, body in objs.items()
                if re.search(rb"/XFA[\s/\[]", body)]
        if not acro:
            return out
        # Fallback for a file whose catalog/AcroForm reference cannot be read:
        # an incremental update appends a later object number.
        num, body = max(acro, key=lambda kv: kv[0])
    m = re.search(rb"/XFA\s*\[(.*?)\]", body, re.S)
    if m:
        for name, onum in re.findall(rb"\(([^)]*)\)\s*(\d+)\s+0\s+R", m.group(1)):
            pname = name.decode("latin-1")
            # A digit string from the PDF is untrusted: `int()` on a 5000-digit
            # object number raises ValueError past CPython's conversion limit.
            onum = _pdf_small_int(onum)
            if onum is None:
                continue
            pbody = objs.get(onum)
            text = (_obj_stream_text(pbody, objects=resolve)
                    if pbody is not None else None)
            if text is None:
                continue
            if b"xfa:datasets" in text or b"<xfa:data" in text:
                answers = [(name, value)
                           for name, value in _xfa_leaf_values(
                               text.decode("utf-8", "replace"))
                           if value.strip()]
                out["packets"][pname] = (onum, len(answers), text)
            else:
                out["packets"][pname] = (onum, 0, text)
        out["resolved"] = bool(out["packets"])
    else:
        # A single-stream /XFA: the whole XDP is in one object; its datasets
        # packet is the part this report needs.
        sm = re.search(rb"/XFA\s+(\d+)\s+0\s+R", body)
        if sm:
            onum = _pdf_small_int(sm.group(1))
            if onum is not None:
                text = _obj_stream_text(objs.get(onum, b""), objects=resolve)
                if text and b"xfa:data" in text:
                    answers = [(name, value)
                               for name, value in _xfa_leaf_values(
                                   text.decode("utf-8", "replace"))
                               if value.strip()]
                    out["packets"]["<single-stream>"] = (onum, len(answers), text)
                    out["resolved"] = True
    out["live_datasets"] = [k for k, v in out["packets"].items()
                            if v[2] and (b"xfa:datasets" in v[2] or b"<xfa:data" in v[2])]
    return out


def _xfa_packet_summary(path: Path) -> dict:
    """The LIVE dataset's answer count, plus any STALE duplicate packet set.

    A form saved twice carries the original (often empty) packet set AND the
    saved one, and the two disagree -- the 2026-10-15 operator's audit of the
    CopyNumBench Reporting Summary reported "the XFA dataset the file actually
    uses is empty" about a form whose live dataset carries 48 answers (the
    empty one is the STALE copy, object 76, while the live /XFA array names
    object 275). Both readings are reachable: a strict reader resolves the
    latest object (the answers show), some XFA processors and text tools take the
    first packet (the form reads BLANK). That is a deliverable defect either way,
    so the count of each side is reported and the caller words its row from
    them.
    """
    data = _read_pdf_bounded(path)
    if data is None:
        return {}
    is_xfa, _all_answers, is_shell = _xfa_dataset_report(Path(path))
    live = xfa_live_packets(Path(path))
    out = {"is_xfa": is_xfa, "is_shell": is_shell, "resolved": bool(live.get("resolved")),
           "live_answers": 0, "live_objects": [], "stale_answers": 0, "stale_objects": [],
           "packets": live.get("all_datasets") or 0}
    live_nums = set()
    for name, (onum, count, text) in (live.get("packets") or {}).items():
        if not text or not (b"xfa:datasets" in text or b"<xfa:data" in text):
            continue
        live_nums.add(onum)
        out["live_objects"].append(onum)
        out["live_answers"] = max(out["live_answers"], int(count))
    live_texts = {v[2].decode("utf-8", "replace")
                  for v in (live.get("packets") or {}).values() if v[2]}
    for rec in _xfa_dataset_packet_records(data):
        text = rec["text"]
        if not out["resolved"] or text in live_texts:
            continue
        # A dataset packet the /XFA array does not name: a stale copy from an
        # earlier save. Its own answer count is what a reader taking "the first
        # packet" would see.
        answers = sum(1 for _name, value in _xfa_leaf_values(text)
                      if value.strip())
        out["stale_answers"] = max(out["stale_answers"], answers)
        onum = rec.get("object")
        if onum is not None and onum not in out["stale_objects"]:
            out["stale_objects"].append(onum)
    out["stale_objects"].sort()
    return out


def xfa_dataset_answers(path: Path, limit: int = 400) -> list:
    """[(field name, answer)] of the richest XFA dataset packet (or []).

    `limit` bounds a caller's listing; `None` returns every answer. The
    readable export passes None: it promises "every answer", while the FMT gate
    counts every non-empty leaf (`_xfa_dataset_report`), so a form with more
    than `limit` answers was reported as N filled and exported as N-1.

    The LIVE packet wins when the AcroForm's own `/XFA` array can be read: the
    export must show the answers the form actually carries, and reading a stale
    duplicate instead is how "the form is filled" and "the form is blank" were
    both argued about the same file in 2026-10-15.
    """
    data = _read_pdf_bounded(path)
    if data is None:
        return []
    live = xfa_live_packets(Path(path))
    if live.get("resolved"):
        for name in live.get("live_datasets") or []:
            text = live["packets"].get(name, (None, 0, None))[2]
            if not text:
                continue
            answers = [(name, value)
                       for name, value in _xfa_leaf_values(
                           text.decode("utf-8", "replace"))
                       if value.strip()]
            if answers:
                return answers if limit is None else answers[:limit]
    best = []
    for _off, text in _xfa_dataset_packets(data):
        answers = [(name, value) for name, value in _xfa_leaf_values(text)
                   if value.strip()]
        if len(answers) > len(best):
            best = answers
    return best if limit is None else best[:limit]


def xfa_export_text(path: Path) -> str:
    """A readable rendering of a filled XFA form (the answer to the shell).

    This is what the pipeline can produce offline: the editor/reviewer can
    read every answer even when their viewer shows the Adobe placeholder. It is
    NOT a layout reproduction of the journal's form (that needs Acrobat), so the
    pipeline ships it beside the original and says so.
    """
    answers = xfa_dataset_answers(path, limit=None)
    if not answers:
        return ""
    lines = [f"Readable export of the XFA form data in {Path(path).name}",
             "Generated by paper_docx_format.py xfa-export (the PDF's own text layer "
             "shows the Adobe placeholder outside Acrobat).", ""]
    for name, value in answers:
        lines.append(f"[{name}]")
        lines.append(value)
        lines.append("")
    return "\n".join(lines)


def _pdf_carries_an_image(path: Path) -> bool:
    """True when the PDF embeds an image (a text-less figure/scan is EXPECTED).

    `FMT-PDF3` exists for an export that lost its content, not for a figure
    saved as a PDF: the common case of a raster figure (or a scanned page) has
    no extractable text and is perfectly valid, so the check must not report it.
    Reads the object structure first, then looks for a JPEG/PNG stream when the
    object dictionary is compressed.
    """
    data = _read_pdf_bounded(path)
    if data is None:
        return False
    if re.search(rb"/Subtype\s*/Image", data):
        return True
    for m in re.finditer(rb"(?<!end)stream(?:\r\n|\r|\n)", data):
        start = m.end()
        end = data.find(b"endstream", start)
        if end < 0:
            continue
        raw = data[start:end]
        if raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
            return True
        try:
            dec = _inflate_bounded(raw)
        except zlib.error:
            continue
        if dec is not None and (dec[:3] == b"\xff\xd8\xff"
                                or dec[:8] == b"\x89PNG\r\n\x1a\n"):
            return True
    return False


def _pdf_image_pages(path: Path):
    """`{page: {image signature}}` from `pdfimages -list`, or None.

    A figure-only page has no text layer, so the text-based blankness verdict
    cannot tell it from a blank page. This is the per-page fact that can. The
    signature (type, pixel dimensions, encoded size, ratio) additionally lets the
    caller recognise the SAME image repeated page after page -- a running-head or
    footer logo, which is furniture, not body content.
    """
    exe = shutil.which("pdfimages")
    if not exe:
        return None
    try:
        rc, stdout, _err = _run_text_tool([exe, "-list", str(path)], 60)
    except (OSError, subprocess.SubprocessError):
        return None
    if rc != 0:
        return None
    pages = {}
    for line in (stdout or "").splitlines():
        parts = line.split()
        # page num type width height color comp bpc enc interp object-id x-ppi y-ppi size ratio
        if len(parts) < 6 or not (parts[0].isdigit() and parts[1].isdigit()):
            continue
        sig = (parts[2], parts[3], parts[4], parts[-2], parts[-1])
        pages.setdefault(int(parts[0]), set()).add(sig)
    return pages


def pdf_artifact_rows(path: Path, text: str = None, pages=None) -> list:
    """FMT-PDF1..7 for one PDF (empty list = nothing proven wrong)."""
    rows = []
    name = Path(path).name
    if text is None:
        exe = shutil.which("pdftotext")
        if exe:
            try:
                _rc, stdout, _err = _run_text_tool(
                    [exe, "-layout", str(path), "-"], 60)
                text = stdout or ""
            except (OSError, subprocess.SubprocessError) as e:
                # The module's contract is to REPORT a row, never to raise out of
                # a scan; a stalled/failing pdftotext degrades exactly like the
                # "pdftotext not available" branch below (the sibling helpers
                # catch this same tuple).
                print(f"warning: pdftotext failed on {Path(path).name} "
                      f"({type(e).__name__}); the PDF's text layer was not read",
                      file=sys.stderr)
                text = ""
        else:
            text = ""
    body = (text or "").strip()
    is_xfa, non_empty, is_shell = _xfa_dataset_report(Path(path))
    pack = _xfa_packet_summary(Path(path)) if is_xfa else {}
    if pack.get("resolved"):
        # With the live packet known, the FILLED/UNFILLED question is decided by
        # the packet the AcroForm actually reads (`live_answers`), not by "some
        # packet somewhere has text".
        non_empty = int(pack.get("live_answers") or 0)
    strong = bool(PDF_PLACEHOLDER_STRONG_RE.search(body)) and len(body) < 1500
    if strong and not is_shell:
        # The bare "Please wait..." fallback must not flag ordinary prose. It
        # fires only for a document that is (or may be) a form: pdfinfo reported
        # one, or pdfinfo is unavailable to disprove it.
        form_line = _pdfinfo_form(Path(path))
        strong = form_line == "" or "none" not in form_line.lower()
    placeholder = bool(PDF_PLACEHOLDER_RE.search(body)) or strong or is_shell
    if placeholder:
        evidence = (f"rendered text is the Adobe placeholder ({len(body)} chars)"
                    if body else "the PDF's own streams carry the Adobe placeholder text")
        rows.append({"rule": "FMT-PDF1", "severity": "high", "document": name,
                     "location": "-",
                     "evidence": evidence,
                     "detail": "this PDF is a form SHELL: readers other than Adobe "
                               "Acrobat render only 'Please wait...', so any content it is "
                               "supposed to carry is invisible to the editor, the reviewer "
                               "and the submission system; flatten it before shipping",
                     "fix": "manual", "protected": False})
    if is_xfa and non_empty == 0:
        if pack.get("resolved") and int(pack.get("stale_answers") or 0) > 0:
            # The answers EXIST, but only in a packet set the /XFA array does not
            # name: no reader reaches them, and the form reads blank.
            rows.append({"rule": "FMT-PDF5", "severity": "high", "document": name,
                         "location": "-",
                         "evidence": f"the /XFA array names a dataset with 0 answers while the "
                                     f"file carries a SECOND (unreferenced) packet set with "
                                     f"{pack['stale_answers']} non-empty value(s)",
                         "detail": "the mandatory form's OWN data layer is EMPTY: the answers "
                                   "live in an unreferenced copy of the packet set that no "
                                   "reader, conversion or submission system resolves. Open the "
                                   "file in Adobe Acrobat, re-enter/confirm the answers and "
                                   "export a flattened PDF (the pipeline's `xfa-export` renders "
                                   "the unreferenced copy so nothing is lost in the meantime)",
                         "fix": "manual", "protected": False})
        else:
            rows.append({"rule": "FMT-PDF2", "severity": "high", "document": name,
                         "location": "-",
                         "evidence": "XFA/LiveCycle form whose dataset packet(s) carry no "
                                     "non-empty answer",
                         "detail": "the form ships UNFILLED (every field is empty or default); "
                                   "fill it in the Adobe reader (or replace it with a flattened "
                                   "PDF) before submitting",
                         "fix": "manual", "protected": False})
    elif is_xfa and non_empty > 0 and placeholder:
        # The form IS filled; the defect is only the delivery format. Reported
        # separately so the instruction is "flatten" (an export step), never
        # "fill" (which would overwrite real answers). `xfa-export` writes the
        # readable rendering this row's detail points at.
        rows.append({"rule": "FMT-PDF4", "severity": "high", "document": name,
                     "location": "-",
                     "evidence": f"XFA/LiveCycle form with {non_empty} non-empty answer(s) "
                                 f"but the placeholder is what a non-Acrobat reader shows",
                     "detail": "the mandatory form is FILLED but delivered as a shell: the "
                               "answers live only in the XFA data layer. Open it in Adobe "
                               "Acrobat Reader and export a flattened, text-readable PDF (the "
                               "pipeline's `xfa-export` writes a readable rendering of every "
                               "answer beside the package for reference)",
                     "fix": "manual", "protected": False})
        if pack.get("resolved") and int(pack.get("packets") or 0) > 1:
            # The file carries TWO packet sets. The live one is read here; a
            # strict XFA processor that takes the first shows the other, and the
            # 2026-10-15 audit of this very file read it as BLANK for that reason.
            rows.append({"rule": "FMT-PDF6", "severity": "medium", "document": name,
                         "location": "-",
                         "evidence": f"{pack['packets']} XFA packet set(s) in one file: the "
                                     f"/XFA array names the filled one "
                                     f"({pack.get('live_answers')} answer(s), object(s) "
                                     f"{pack.get('live_objects')}), and a stale copy with "
                                     f"{pack.get('stale_answers')} non-empty value(s) is still "
                                     f"in the file",
                         "detail": "this form was saved twice, so it carries an older and a "
                                   "newer packet set. A reader that resolves PDF objects "
                                   "strictly shows the answers; one that takes the first packet "
                                   "shows an empty form (that is how the same file reads as "
                                   "'blank' to a text tool or a strict XFA processor, including "
                                   "some editorial systems and the operator's own audit). "
                                   "Open it in Adobe Acrobat and use 'Save As' to write a "
                                   "single-set file, or export a flattened PDF "
                                   "(`xfa-export` renders the live answers for reference)",
                         "fix": "manual", "protected": False})
    elif not body and (pages or 0) >= 1 and not _pdf_carries_an_image(Path(path)):
        rows.append({"rule": "FMT-PDF3", "severity": "medium", "document": name,
                     "location": "-",
                     "evidence": f"{pages} page(s), no extractable text",
                     "detail": "the PDF carries no extractable text and no embedded image: "
                               "an empty export rather than a rendered document",
                     "fix": "manual", "protected": False})
    if body:
        note = pdf_production_note(body)
        if note:
            rows.append({"rule": "FMT-PDF7", "severity": "medium", "document": name,
                         "location": "-", "evidence": f"the opening text explains how the "
                         f"document was produced: {note!r}",
                         "detail": "a submitted document may not narrate its own PRODUCTION: "
                                   "this reads as an internal step note to a reviewer, and it "
                                   "tells the journal the file is a substitute for the "
                                   "document it asked for. Ship the document itself (the "
                                   "venue's own form where one was requested), or keep the "
                                   "explanatory note outside the submission.",
                         "fix": "manual", "protected": False})
    # The FORMAT_SCAN row contract: EVERY row carries a `tier`.
    _fill_missing_row_tiers(rows)
    return rows


# FMT-PDF7 (2026-10-15): a submitted PDF whose OPENING text narrates how the file
# was produced. The CNB package shipped a rebuilt Reporting Summary whose first
# paragraph read "Reporting Summary Nature Portfolio life-sciences reporting
# summary: a static rendering of the form's own questions and the author's own
# answers, because the submitted PDF is an Adobe LiveCycle form whose static page
# shows only a viewer placeholder. Sections the form leaves empty are omitted."
# -- a reviewer's opening line was an explanation of the pipeline's substitute,
# and the round's own judge filed it (r1-D0016) while no delivered status line
# mentioned it. The match is deliberately narrow: a MANUSCRIPT never opens with
# these phrases, and the pattern is anchored to the first ~1200 characters so a
# Methods sentence about "the rendering pipeline" cannot trigger it.
PDF_PRODUCTION_NOTE_RE = re.compile(
    r"(?i)\b(?:a\s+)?static\s+rendering\s+of\s+the\s+form\b"
    r"|\bsubmitted\s+PDF\s+is\s+an?\s+(?:Adobe\s+)?(?:LiveCycle|XFA|AcroForm)\b"
    r"|\bviewer\s+placeholder\b"
    r"|\bsections\s+the\s+form\s+leaves\s+empty\s+are\s+omitted\b"
    r"|\brendering\s+of\s+the\s+form'?s\s+own\s+questions\b")


def pdf_production_note(text: str) -> str:
    """The FMT-PDF7 evidence string for a PDF's text ("" = no production note)."""
    head = str(text or "")[:1200]
    m = PDF_PRODUCTION_NOTE_RE.search(head)
    if not m:
        return ""
    return head[max(0, m.start() - 60):m.end() + 60].replace("\n", " ").strip()


def check_pdf(path: Path, policy: dict) -> dict:
    # A FIFO named `trap.pdf` was handed straight to pdftotext, which blocked on
    # the open until the 60 s runner timeout (and blocked the whole scan). A
    # PDF is a regular file; a symlink's target is outside the package. A
    # MISSING path keeps the historical pdftotext path (it reports the same
    # unreadable-PDF row), so callers that hand a to-be-rendered name through
    # are not turned into an input-path error by this guard.
    _p = Path(path)
    if _p.is_symlink() or (_p.exists() and not _p.is_file()):
        problem = _input_file_problem(_p)
        if problem:
            return {"file": str(path), "pages": 0, "blank_pages": [], "ok": False,
                    "rows": [{"rule": "FMT-S2", "severity": "high",
                              "document": Path(path).name, "location": "-",
                              "evidence": f"not a readable PDF input: {problem}",
                              "detail": "the PDF could not be read; no blank-page "
                                        "verdict is possible",
                              "fix": "manual", "protected": False,
                              "tier": tier_of("FMT-S2")}]}
    if not shutil.which("pdftotext"):
        return {"file": str(path), "pages": 0, "blank_pages": [], "ok": None,
                "rows": [{"rule": "FMT-S2", "severity": "low", "document": path.name,
                          "location": "-", "evidence": "pdftotext not available",
                          "detail": "cannot check pages for blankness", "fix": "manual",
                          "protected": False, "tier": tier_of("FMT-S2")}]}
    try:
        rc, stdout, stderr = _run_text_tool(["pdftotext", "-layout", str(path), "-"], 60)
    except (OSError, subprocess.SubprocessError) as e:
        # A timeout/wedged child re-raised subprocess.TimeoutExpired straight out
        # of the scan (60 s in, on exactly the large or pathological PDF this
        # check exists for). Report it like any other unreadable input instead.
        return {"file": str(path), "pages": 0, "blank_pages": [], "ok": False,
                "rows": [{"rule": "FMT-S2", "severity": "high", "document": path.name,
                          "location": "-",
                          "evidence": f"pdftotext failed: {type(e).__name__}"
                                      + (f": {e}" if str(e) else ""),
                          "detail": "the PDF could not be read (pdftotext did not finish); "
                                    "no blank-page verdict is possible",
                          "fix": "manual", "protected": False,
                          "tier": tier_of("FMT-S2")}]}
    if rc != 0:
        # An unreadable/missing PDF yields empty text, which parses as 0 pages
        # and 0 blank pages: reporting that as clean is a false pass on the one
        # input the check must never pass.
        detail = (stderr or stdout or "").strip().replace("\n", " ")[:200]
        return {"file": str(path), "pages": 0, "blank_pages": [], "ok": False,
                "rows": [{"rule": "FMT-S2", "severity": "high", "document": path.name,
                          "location": "-",
                          "evidence": f"pdftotext exited {rc}"
                                      + (f": {detail}" if detail else ""),
                          "detail": "the PDF could not be read; no blank-page verdict "
                                    "is possible",
                          "fix": "manual", "protected": False,
                          "tier": tier_of("FMT-S2")}]}
    txt = stdout
    res = blank_pages_in_text(txt)
    blank = res["blank_pages"]
    image_gap = None
    if blank:
        # A page carrying only an embedded image has no text layer; it is not a
        # blank page (a figure-only page is a valid deliverable). But a running
        # header/footer logo is an image too, drawn on every page, so an image
        # alone does not prove the BODY has content: exclude only an image that
        # is not repeated across the document, the same test
        # blank_pages_in_text() applies to repeated text lines.
        image_pages = _pdf_image_pages(path)
        if image_pages is None:
            # Without pdfimages a figure-only page is indistinguishable from a
            # blank page. Treating it as definitively blank (for any PDF that is
            # not a single image page) filed false high-severity FMT-S2 rows;
            # record the tool gap instead and give no blank-page verdict.
            image_gap = {
                "rule": "FMT-S2", "severity": "low", "document": path.name,
                "location": "-",
                "evidence": "pdfimages not available: figure-only pages cannot "
                            "be distinguished from blank pages",
                "detail": "the blank-page check is a named gap for this PDF "
                          "(install pdfimages to complete it)",
                "fix": "manual", "protected": False}
            image_pages = set()
            blank = []
        else:
            freq = Counter(sig for sigs in image_pages.values() for sig in sigs)
            furniture = {sig for sig, count in freq.items()
                         if count >= max(2, int(0.6 * res["pages"]))}
            image_pages = {page for page, sigs in image_pages.items()
                           if any(sig not in furniture for sig in sigs)}
        blank = [i for i in blank if i not in image_pages]
    rows = [{"rule": "FMT-S2", "severity": "high", "document": path.name,
             "location": f"page {i}", "evidence": "page carries no body text",
             "detail": "blank page in the rendered document (header/footer only)",
             # a PDF page is re-rendered, never patched in place: `_fix_kind`
             # classes FMT-S2 as manual, and a "mechanical" label here promised
             # a repair no tool can perform on the artifact
             "fix": "manual", "protected": False}
            for i in blank if len(blank) > policy["blank_page_tolerance"]]
    if image_gap is not None:
        rows.append(image_gap)
    # The artifact checks (FMT-PDF1..7) run on the SAME extraction: a form shell
    # has one non-blank page and would otherwise pass as clean.
    rows.extend(pdf_artifact_rows(path, text=txt, pages=res["pages"]))
    _fill_missing_row_tiers(rows)
    only_gap = bool(image_gap is not None and len(rows) == 1)
    return {"file": str(path), "pages": res["pages"], "blank_pages": blank,
            "furniture": res["furniture"][:5], "rows": rows,
            # A skipped tool is reported as skipped, never as a clean pass.
            "ok": None if only_gap else not rows}


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def _missing_paths(paths) -> list:
    """The paths the CALLER named that do not exist.

    `scan_paths`/`validate_paths` skip an absent path silently, which is right
    inside a directory walk but wrong for a path the operator typed: a typo
    printed "OOXML formatting: clean" / "validation: 0 file(s), 0 failure(s)"
    with exit 0, i.e. a check that read nothing reported a clean result
    (AGENTS.md: a skipped integrity check is reported as skipped).
    """
    return [str(p) for p in paths if not Path(p).exists()]


# =====================================================================
# LAYOUT INTEGRITY (rules FMT-TB4, FMT-TB5, FMT-S10, FMT-IM4, FMT-IM5,
# FMT-T6h) -- the classes a text-only scan cannot see and a renderer
# resolves differently from Word.
#
# * FMT-TB4: `w:tblGrid` disagrees with the cells' `w:tcW`. Word lays a
#   table out from the cell widths when they are present; LibreOffice (and
#   several PDF converters) use the grid. A package edited on one side
#   only therefore renders one way in Word and another in production. The
#   repair rewrites the grid from the cells (the cells carry the content
#   and sum to the table width).
# * FMT-TB5: an identifier token (a dataset/accession id) cannot fit its
#   column at the cell font size, so it breaks mid-token. The repair takes
#   the deficit from the widest slacker column.
# * FMT-S10: a referenced header/footer part carries more than one PAGE
#   field, so an even page can print two page numbers (or a stale one).
#   The repair keeps the first field-only paragraph and deletes the rest.
# * FMT-IM4: a raster image is placed at a width that yields fewer than
#   `policy["min_image_dpi"]` dpi (advisory by default; the venue profile
#   may set the number it actually states).
# * FMT-IM5: a figure's own label spells a manuscript term differently
#   ("PRIME_BARank" vs "PRIME_BArank", "Hetero clitic" vs
#   "Heteroclitic", "FastQ" vs "FASTQ"). OCR the submitted raster and
#   compare against the manuscript's own vocabulary; no OCR engine is a
#   recorded gap, never a silent pass.
# * FMT-T6h: inside a bibliography entry, a bold run covers a year or a
#   page range. The house style bolds the volume only; a field result that
#   bolds more is a rendered-field defect (the cnb ref 15 shape).
# --------------------------------------------------------------------------

# A token the table must NOT break inside. Three shapes the round-2 CNB/neohet
# packages shipped as broken cells:
#   * dataset/accession ids (`D01M07AA0`, `SRR28357490`) -- the original rule;
#   * allele names (`HLA-A*02:01`, `H2-K^b^`, `H-2Db`) -- the MHC column of the
#     neohet Table 3 printed `HLA-` / `A*02:01`;
#   * hyphenated compound labels that read as one term (`MHC-anchor`,
#     `TCR-facing`) -- the same table printed `MHC-` / `anchor` and
#     `TCR-` / `facing`.
# `*`, `^`, `:` and `.` are part of an identifier; whitespace is the only
# separator the width test needs.
TABLE_IDENTIFIER_RE = re.compile(
    r"^(?:"
    r"[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)*\d[A-Z0-9]*"            # D01M07AA0
    r"|HLA-[A-Z]\*?\d{2}:\d{2}"                               # HLA-A*02:01
    r"|H2-[A-Za-z0-9^]+"                                      # H2-K^b^
    r"|H-2[A-Za-z0-9^]+"                                      # H-2Db
    # Structural table labels, not every hyphenated adjective: `PWM-derived`
    # may break at its hyphen, while `MHC-anchor`/`TCR-facing` are the cell
    # values that read as one term.
    r"|(?:MHC|TCR|HLA|H2|H-2|CNV|CN|DNA|RNA|scWGS|scRNA|FISH|PCR)"
    r"-(?:anchor|facing|specific|derived|based|positive|negative|like|dependent)"
    r")$")
TABLE_TOKEN_FALLBACK_PT = 10.0
TABLE_CHAR_WIDTH_EM = 0.55          # conservative advance for a serif face
TABLE_MIN_SLACK_TWIPS = 500         # never shrink a column below this slack
# A PAGE field is serialized in one of two shapes: the long `w:fldChar`/
# `w:instrText` form, or a single `w:fldSimple w:instr=" PAGE ..."` element
# (the shape this module's own `_SIMPLE_PAGE_FOOTER` emits). Both are PAGE
# fields to Word, so both count here.
PAGE_FIELD_INSTR_RE = re.compile(
    r"<w:instrText[^>]*>\s*PAGE\b"
    r"|<w:fldSimple\b[^>]*\bw:instr\s*=\s*[\"']\s*PAGE\b", re.I)
RASTER_IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|gif|bmp|tiff?)$", re.I)
BIB_SKIP_FIELD_RE = re.compile(
    r"(?is)\b(?:abstract|keywords?|annote|file|urldate|doi|issn|eprint)\s*=\s*\{.*?\}\s*,?")


def _token_width_twips(token: str, font_pt: float) -> int:
    """Conservative rendered width of one unbreakable token, in twips."""
    return int(len(token) * font_pt * TABLE_CHAR_WIDTH_EM * 20)


def _cell_font_pt(styles: dict, cell: str) -> float:
    """The largest run size in a cell, else its paragraph style's, else 10 pt."""
    sizes = []
    live_cell = _mask_noncontent(cell)
    for tag in re.findall(r'<w:sz(?=[\s/>])[^>]*>', live_cell):
        val = attr_of(tag, "w:val")
        if val is not None and val.isascii() and val.isdecimal():
            # Bounded parse: a 5000-digit w:sz otherwise raised ValueError
            # (CPython 3.11+'s int() limit) out of the whole package scan
            # (F027), like the unbounded grid width `_table_grid_widths`
            # already refuses.
            if len(val) > 6:
                continue
            sizes.append(int(val) / 2.0)
    if sizes:
        return max(sizes)
    # `attr_of` accepts either legal quote style (and any attribute order): the
    # double-quote-only read returned None for `w:pStyle w:val='...'` and the
    # cell was measured at the 10 pt fallback.
    st = re.search(r"<w:pStyle(?=[\s/>])[^>]*>", live_cell)
    sid = attr_of(st.group(0), "w:val") if st else None
    if sid:
        sz = style_sz(styles, sid)
        if sz:
            try:
                return int(sz) / 2.0
            except ValueError:
                pass
    return TABLE_TOKEN_FALLBACK_PT


def _table_grid_widths(tbl: str) -> list:
    grid = re.search(r"<w:tblGrid(?=[\s/>])[\s\S]*?</w:tblGrid\s*>", tbl, re.S)
    if not grid:
        return []
    # Bounded parse: a well-formed document may carry a 5000-digit width and
    # Python 3.11+ refuses `int()` on it (the caller's try/except has already
    # ended, so the whole package scan crashed). An unparseable grid means the
    # table cannot be laid out: return [] so the caller skips it.
    widths = []
    for tag in re.findall(r'<w:gridCol(?=[\s/>])[^>]*>', grid.group(0)):
        x = attr_of(tag, "w:w")
        if x is None or not (x.isascii() and x.isdecimal()):
            continue
        if len(x) > 6:
            return []
        widths.append(int(x))
    return widths


def _table_cell_widths(row: str) -> list:
    """[(tcW | None, gridSpan), ...] for one table row, in column order.

    Only a `dxa` width is a number of twips. `pct` says percent and `auto`
    says "let Word decide"; treating either as twips made a 50% column read as
    2500 twips and a 4500-twip table get rewritten to 2500. A non-dxa cell
    yields None, which makes the caller skip the table rather than "repair" it
    from a number that measures something else.
    """
    out = []
    for _s, _e, cell in _spans(row, CELL_TOKENS):
        # Read the LIVE properties only: a commented-out w:tcW before the live
        # one supplied the table's geometry and rewrote the live grid (F38).
        live_cell = _mask_noncontent(cell)
        tcpr = re.search(r"<w:tcPr(?=[\s/>])[\s\S]*?</w:tcPr\s*>", live_cell, re.S)
        width, span = None, 1
        if tcpr:
            body = tcpr.group(0)
            m = re.search(r"<w:tcW(?=[\s/>])[^>]*>", body)
            if m:
                kind = (attr_of(m.group(0), "w:type") or "dxa").lower()
                raw = attr_of(m.group(0), "w:w")
                if kind == "dxa" and raw is not None:
                    try:
                        width = int(raw)
                    except ValueError:
                        width = None
            # XML allows single-quoted attributes: a legal `w:val='2'` was
            # read as span 1, so a merged cell was not recognised and the
            # geometry rules could rewrite a misaligned grid (F040).
            gs = re.search(r"<w:gridSpan(?=[\s/>])[^>]*>", body)
            gs_val = attr_of(gs.group(0), "w:val") if gs else None
            try:
                span = int(gs_val) if gs_val is not None else 1
            except ValueError:
                span = 1
        out.append((width, span))
    return out


def _table_cell_margins(tbl: str) -> tuple:
    m = re.search(r"<w:tblCellMar(?=[\s/>])[\s\S]*?</w:tblCellMar\s*>", tbl)
    if not m:
        return (108, 108)

    def _side(name: str) -> int:
        tag = re.search(rf"<w:{name}(?=[\s/>])[^>]*>", m.group(0))
        val = attr_of(tag.group(0), "w:w") if tag else None
        try:
            return int(val)
        except (TypeError, ValueError):
            return 108

    return (_side("left"), _side("right"))


def table_layout_rows(xml: str, styles: dict, doc: str, policy: dict = None) -> list:
    """FMT-TB4 (grid vs cells) and FMT-TB5 (an identifier cannot fit)."""
    rows = []
    for ti, (s, e) in enumerate(_table_spans(xml or "")):
        tbl = xml[s:e]
        # A nested table inside a cell makes the flat row/cell spans
        # ambiguous; skip it (the visual check owns that shape).
        if len(re.findall(r"<w:tbl(?=[\s>])", tbl)) > 1:
            continue
        grid = _table_grid_widths(tbl)
        trs = _spans(tbl, ROW_TOKENS)
        if not grid or not trs:
            continue
        first = _table_cell_widths(trs[0][2])
        if len(first) != len(grid) or any(w is None for w, _sp in first):
            continue
        # A merged cell (gridSpan) means the column geometry is not a simple
        # grid; a mechanical width rewrite could misalign it. Report nothing
        # this tool cannot repair -- the visual check owns that table.
        if any(sp != 1 for tr in trs for _w, sp in _table_cell_widths(tr[2])):
            continue
        cells = [w for w, _sp in first]
        header = " ".join(table_first_row_cells(tbl))[:60]
        left, right = _table_cell_margins(tbl)
        if cells != grid:
            rows.append({
                "rule": "FMT-TB4", "severity": "medium", "document": doc,
                "location": f"table {ti + 1} ({header})",
                "evidence": (f"w:tblGrid = {grid}, but the header row's cells carry "
                             f"w:tcW = {cells}; the two disagree about the column widths"),
                "detail": ("Word lays the table out from the cells when w:tcW is present "
                           "and LibreOffice from the grid, so the same package renders "
                           "differently in Word and in a PDF converter (a column can break "
                           "an identifier mid-token in one and not the other). Rewrite "
                           "w:tblGrid from the cells, or edit both together"),
                "fix": "mechanical", "protected": False, "tier": tier_of("FMT-TB4"),
                "_table": ti, "_grid": grid, "_cells": cells})
        widths = [min(g, c) for g, c in zip(grid, cells)]
        widest = {}
        for ci in range(len(grid)):
            toks, pt = [], TABLE_TOKEN_FALLBACK_PT
            for tr in trs:
                cs = _table_cell_widths(tr[2])
                if ci >= len(cs) or cs[ci][1] != 1:
                    continue
                cell = _spans(tr[2], CELL_TOKENS)[ci][2]
                toks += [t for t in re.split(r"\s+", " ".join(text_of(cell).split()))
                         if TABLE_IDENTIFIER_RE.match(t)]
                pt = max(pt, _cell_font_pt(styles, cell))
            if not toks:
                continue
            longest = max(set(toks), key=lambda t: (len(t), t))
            need = _token_width_twips(longest, pt) + left + right
            widest[ci] = need
            if need > widths[ci]:
                _deficit = need - widths[ci]
                _slack = sum(max(0, widths[k] - TABLE_MIN_SLACK_TWIPS)
                             for k in range(len(widths))
                             if k != ci and widths[k] > 800)
                _infeasible = _slack < _deficit
                rows.append({
                    "rule": "FMT-TB5", "severity": "medium", "document": doc,
                    "location": f"table {ti + 1} ({header}) column {ci + 1}",
                    "evidence": (f"the identifier {longest!r} needs about {need} twips at "
                                 f"{pt:g} pt but the column is {widths[ci]} twips wide "
                                 f"(usable {widths[ci] - left - right}); it will break "
                                 f"mid-token"),
                    "detail": ("an identifier may not wrap inside itself: widen the column "
                               "or narrow the longest label; a broken id cannot be copied or "
                               "matched to Table/Figure call-outs"),
                    "fix": ("manual" if _infeasible else "mechanical"),
                    "protected": False, "tier": tier_of("FMT-TB5"),
                    **({"detail_extra": (
                        f"the deficit ({_deficit} twips) exceeds the other columns' "
                        f"available slack ({_slack} twips above the {TABLE_MIN_SLACK_TWIPS}-twip "
                        f"floor), so no mechanical width rewrite can fit this identifier")}
                       if _infeasible else {}),
                    "_table": ti, "_col": ci, "_need": need, "_grid": grid,
                    "_cells": cells, "_widths": widths})
    return rows


def table_layout_fixes(xml: str, rows: list) -> list:
    """(start, end, new_table) edits for FMT-TB4/FMT-TB5, text untouched.

    Every splice is computed against the ORIGINAL table string and applied
    back-to-front: a grid replacement changes the string length, so editing the
    already-replaced table at original row offsets would corrupt it.
    """
    by_table = {}
    for r in rows:
        if r.get("rule") in ("FMT-TB4", "FMT-TB5") and "_table" in r:
            by_table.setdefault(r["_table"], []).append(r)
    edits = []
    spans = _table_spans(xml or "")
    for ti, rs in sorted(by_table.items()):
        if ti >= len(spans):
            continue
        s, e = spans[ti]
        tbl = xml[s:e]
        if len(re.findall(r"<w:tbl(?=[\s>])", tbl)) > 1:
            continue
        grid = _table_grid_widths(tbl)
        trs = _spans(tbl, ROW_TOKENS)
        if not grid or not trs:
            continue
        first = _table_cell_widths(trs[0][2])
        if len(first) != len(grid) or any(w is None for w, _sp in first):
            continue
        if any(sp != 1 for tr in trs for _w, sp in _table_cell_widths(tr[2])):
            continue
        widths = [w for w, _sp in first]
        for r in rs:
            if r.get("rule") != "FMT-TB5":
                continue
            ci, need = r.get("_col"), r.get("_need")
            if ci is None or need is None or need <= widths[ci]:
                continue
            deficit = need - widths[ci]
            # Plan the transfer on a COPY: an infeasible row below is skipped
            # without committing, so a manual FMT-TB5 row never partially
            # mutates the table's column widths (F20).
            candidate = list(widths)
            donors = sorted(((max(0, candidate[k] - TABLE_MIN_SLACK_TWIPS), k)
                             for k in range(len(candidate))
                             if k != ci and candidate[k] > 800), reverse=True)
            remaining = deficit
            for avail, donor in donors:
                if remaining <= 0:
                    break
                give = min(avail, remaining)
                if give <= 0:
                    continue
                candidate[donor] -= give
                candidate[ci] += give
                remaining -= give
            if remaining > 0:
                # Cannot meet the identifier's need without breaking another
                # column below the floor: the row is editorial/manual, not
                # mechanically repairable (F030).
                continue
            widths = candidate
        if widths == grid:
            # No TB5 need could be met (and no TB4 mismatch), so rebuilding an
            # identical grid would only log a repair that changed nothing.
            continue
        edits_in_tbl = []
        gm = re.search(r"<w:tblGrid(?=[\s/>])[\s\S]*?</w:tblGrid\s*>", tbl, re.S)
        if gm:
            edits_in_tbl.append((gm.start(), gm.end(),
                                 "<w:tblGrid>" + "".join(
                                     f'<w:gridCol w:w="{w}"/>' for w in widths)
                                 + "</w:tblGrid>"))
        for ri, (r0, r1, row) in enumerate(trs):
            cs = _table_cell_widths(row)
            # `_table_cell_widths` returns None for a pct/auto cell. Rewriting
            # its number as a twip count while keeping w:type="pct" turned
            # "50%" into "2794%" (the defect this repair exists to fix, in the
            # other direction), so refuse the whole table unless every cell is
            # already dxa.
            if len(cs) != len(widths) or any(sp != 1 for _w, sp in cs) \
                    or any(w is None for w, _sp in cs):
                continue
            cells = _spans(row, CELL_TOKENS)
            for ci, (_w, _sp) in enumerate(cs):
                if ci >= len(cells):
                    break
                cell = cells[ci][2]
                m = re.search(r"<w:tcW(?=[\s/>])[^>]*\bw:w\s*=\s*([\"'])(\d+)\1", cell)
                if not m:
                    continue
                abs_start = r0 + cells[ci][0] + m.start(2)
                abs_end = r0 + cells[ci][0] + m.end(2)
                edits_in_tbl.append((abs_start, abs_end, str(widths[ci])))
        if edits_in_tbl:
            edits.append((s, e, apply_edits(tbl, edits_in_tbl)))
    return edits


def referenced_header_footer_parts(parts: dict, document_xml: str) -> set:
    """{part name} of the header/footer parts the document actually references.

    `analyse_package` deliberately ignores orphan numbered parts (`footer2.xml`
    a template carries but Word never prints). The fixer and its verification
    must use the same set: repairing or failing on an orphan part made a
    scan-clean document's `fix` return `ok: false`.
    """
    rels_name = "word/_rels/document.xml.rels"
    if rels_name not in parts:
        return set()
    rels_xml = _ooxml_part_codec(parts[rels_name])[0] \
        if isinstance(parts[rels_name], bytes) else str(parts[rels_name])
    targets = {}
    for rel in _rels_entries(rels_xml):
        if rel["type"] in ("header", "footer"):
            target = str(rel["target"]).lstrip("/").replace("\\", "/")
            targets[rel["id"]] = (target if target.startswith("word/")
                                  else "word/" + target)
    # The relationship namespace may be bound to any prefix (`rel:id`), not
    # only the usual `r:`; resolve the prefix from the document itself.
    prefixes = _rel_prefixes(document_xml or "") or {"r"}
    ref_ids = set()
    for m in re.finditer(r"<w:(?:header|footer)Reference\b[^>]*>",
                         document_xml or ""):
        rid = _attached_template_rid(m.group(0), prefixes)
        if rid:
            ref_ids.add(rid)
    return {targets[rid] for rid in ref_ids if rid in targets}


def page_field_rows(aux_parts: list, doc: str) -> list:
    """FMT-S10: a referenced header/footer part carries more than one PAGE field."""
    rows = []
    for name, xml in aux_parts:
        # A commented-out PAGE field is not printed: counting raw bytes let a
        # header with one live field look like it had two (F51).
        live_xml = _mask_noncontent(xml or "")
        n = len(PAGE_FIELD_INSTR_RE.findall(live_xml))
        if n <= 1:
            continue
        boxed = 0
        # A legal whitespace close (`</w:txbxContent >`) is the same element; an
        # exact-close pattern missed it, so the note claimed the duplicate
        # fields were not in a floating text box and gave the wrong repair.
        for m in re.finditer(r"<w:txbxContent(?=[\s/>]).*?</w:txbxContent\s*>",
                             live_xml, re.S):
            boxed += len(PAGE_FIELD_INSTR_RE.findall(m.group(0)))
        where = (f"; {boxed} of them sit in a floating text box" if boxed else "")
        rows.append({
            "rule": "FMT-S10", "severity": "medium", "document": doc,
            "location": f"{name}",
            "evidence": f"{n} PAGE fields in one referenced header/footer part{where}",
            "detail": ("two page-number fields print two numbers (or one stale cached "
                       "value) on a page; keep exactly one PAGE field per part"
                       + (". A field inside a floating text box cannot be removed by "
                          "paragraph surgery: delete that text box (or its field) in "
                          "Word, or accept the single remaining field" if boxed else "")),
            # The row is mechanical only when the fixer can actually repair
            # this shape: two fields in one paragraph, non-numeric furniture in
            # a duplicate paragraph and any text box all make it refuse.
            "fix": "mechanical" if page_field_fixes(xml or "") else "manual",
            "protected": False, "tier": tier_of("FMT-S10"),
            "_part": name})
    return rows


def page_field_fixes(part_xml: str) -> list:
    """Delete the field-only paragraphs after the first PAGE paragraph."""
    if "<w:txbxContent" in (part_xml or ""):
        # A nested paragraph inside a text box breaks the flat paragraph-span
        # model; deleting a span could remove the whole floating box or half of
        # it. Leave this shape to the author (the scan still reports it).
        return []
    spans = [(s, e) for s, e, _frag in _spans(part_xml or "", PARA_TOKENS)
             if PAGE_FIELD_INSTR_RE.search(_mask_noncontent(part_xml[s:e]))]
    if len(spans) <= 1:
        return []
    edits = []
    for s, e in spans[1:]:
        para = part_xml[s:e]
        # A drawing, picture, object or bookmark in the paragraph is CONTENT
        # that the text test below cannot see: the whole paragraph span is
        # spliced out, taking the artwork with it, and `fix_package`'s own
        # verification (text + part names, never paragraph children) then
        # certified the loss as a text-identical success. Refuse this shape --
        # the scan leaves it to the author like the text-box case above.
        para_live = _mask_noncontent(para)
        if re.search(r"<w:(?:drawing|pict|object|bookmarkStart|bookmarkEnd|"
                     r"fldData|footnoteReference|endnoteReference|commentReference|"
                     r"txbxContent|sym)(?=[\s/>])", para_live):
            continue
        # Only a paragraph whose VISIBLE text is the page number (the field's
        # cached result) may be removed; a page number sharing a paragraph with
        # other furniture needs the author. The text test alone is not enough:
        # static digits ("2 2024") also match, so the whole paragraph -- and
        # the real year -- used to be spliced out with the duplicate field.
        # Blank the field RESULT ranges and require the remaining text empty.
        visible = text_of(para)
        rest = list(visible)
        for rs, re_ in field_result_text_ranges(para):
            for i in range(max(0, rs), min(len(rest), re_)):
                rest[i] = " "
        if "".join(rest).strip():
            continue
        if visible.strip() and not re.fullmatch(r"[\d\s]+", visible.strip()):
            continue
        edits.append((s, e, ""))
    return edits


BIB_PROSE_FIELDS = ("title", "journaltitle", "booktitle", "maintitle", "subtitle",
                    "shorttitle", "note", "series", "publisher", "school", "institution",
                    "eventtitle")


def bib_prose_paragraphs(text: str) -> list:
    """The PROSE fields of a .bib file, without abstracts/keywords/authors/DOIs.

    The text scan read `abstract = {...}` fields as manuscript prose and filed
    44 long-sentence rows on the CNB `.bib` (each closed by hand). Author lists
    are data too: a 40-name `author = {...}` is not a long sentence. Only the
    fields that carry a printed title/venue/note are returned, one paragraph per
    field; a value with nested braces is skipped rather than mis-parsed.
    """
    out = []
    saw_field = False
    pat = re.compile(r"(?is)\b(" + "|".join(BIB_PROSE_FIELDS) + r")\s*=\s*\{(.*?)\}\s*,?")
    for m in pat.finditer(text or ""):
        saw_field = True
        raw_value = m.group(2)
        if "{" in raw_value:
            # The non-greedy pattern stops at the first `}`, so a nested-brace
            # value (`title = {Growth was {100} percent...}`) would be returned
            # TRUNCATED. The docstring's contract is to skip it, not mis-parse.
            continue
        value = re.sub(r"\s+", " ", re.sub(r"[{}]", "", raw_value)).strip()
        if value:
            out.append(value)
    if out:
        return out
    if saw_field:
        # Recognised fields WERE present; only nested/empty values were skipped.
        # Falling back to the whole-text scan would re-introduce the truncated
        # nested value the loop just refused.
        return []
    # No recognised field: fall back to the old cleaning rather than silently
    # scanning nothing (a class the file does carry must not disappear).
    cleaned = BIB_SKIP_FIELD_RE.sub(" ", text or "")
    cleaned = re.sub(r"[{}@]", " ", cleaned)
    return [p.strip() for p in re.split(r"\n\s*\n", cleaned) if p.strip()]


def _ocr_text(path: Path, psm: str = "3") -> str | None:
    if not shutil.which("tesseract"):
        return None
    try:
        rc, out, _err = _run_text_tool(
            ["tesseract", str(path), "-", "--psm", str(psm)], 120)
    except (OSError, subprocess.SubprocessError):
        return None
    # A non-zero tesseract exit (a corrupt/unsupported image, a write error) is
    # a READ FAILURE, not "the figure has no text": returning "" made the
    # figure-label scan report "no label finding" on artwork it never read.
    return out if rc == 0 else None


def _ocr_text_variants(path: Path) -> list | None:
    """OCR the delivered raster normally and, when ImageMagick is available,
    once more on an inverted/thresholded copy.

    The neohet Figure 1 insets print black type on a dark purple/red disc. The
    normal pass reads the top 'Heteroclitic' and `FastQ` but not the inset
    `Hetero`/`clitic`; a negated grayscale copy reads both. A missing
    `convert` is a recorded gap only for that second pass, never a silent pass
    (the normal pass still runs). None means tesseract itself is missing.
    """
    base = _ocr_text(path)
    if base is None:
        return None
    out = [base]
    if shutil.which("convert"):
        tmp = None
        try:
            tmp = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
            tmp.close()
            rc, _out, _err = _run_text_tool(
                ["convert", str(path), "-colorspace", "Gray", "-negate",
                 "-threshold", "55%", tmp.name], 120)
            if rc == 0:
                # psm 6 (uniform block) reads the inset labels that the
                # default page-segmentation pass drops; psm 3 on the normal
                # copy keeps the top-line terms and the acronym spellings.
                for psm in ("6", "11"):
                    inv = _ocr_text(Path(tmp.name), psm=psm)
                    if inv:
                        out.append(inv)
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            if tmp is not None:
                try:
                    Path(tmp.name).unlink()
                except OSError:
                    pass
    return out


def vocabulary_terms(texts: list, min_count: int = 2) -> list:
    """Capitalised terms the manuscript itself uses at least `min_count` times."""
    counts = Counter()
    for text in texts or []:
        for w in re.findall(r"\b[A-Za-z][A-Za-z0-9_]{3,}\b", text or ""):
            if not any(ch.isupper() for ch in w):
                continue
            if w.lower() in {"this", "that", "these", "those", "with", "from", "table",
                             "figure", "supplementary", "results", "methods", "discussion"}:
                continue
            counts[w] += 1
    return [w for w, n in counts.items() if n >= min_count]


def figure_label_rows(paths: list, terms: list) -> list:
    """FMT-IM5: a figure's OCR text spells a manuscript term differently."""
    rows = []
    # Manuscript terms are only one source of truth. A standard acronym the
    # manuscript happens not to use (the neohet main text never writes "FASTQ")
    # still has one correct spelling, and a figure that prints "FastQ" is a
    # typographic defect even when no manuscript occurrence exists to compare
    # with. Keep the canonical set small and unambiguous.
    canonical = ("FASTQ", "TCR", "MHC", "pMHC", "HLA", "ROC", "AUPRC", "CNV")
    terms = [t for t in dict.fromkeys(
        [t for t in terms or () if t and len(t) >= 3] + list(canonical))
        if len(t) >= 3]
    if not shutil.which("tesseract"):
        return [{"rule": "FMT-IM5", "severity": "low", "document": "-",
                 "location": "figures", "evidence": "tesseract is not installed",
                 "detail": ("figure-label OCR is a categorical gap in this environment: the "
                            "class (artwork label spelling vs the manuscript's terms) was "
                            "NOT examined for these files"),
                 "fix": "manual", "protected": False, "tier": tier_of("FMT-IM5")}]
    def split_form(term: str, text: str) -> bool:
        """True when the term's two halves appear as SEPARATE words.

        The original pattern only allowed whitespace/hyphens BETWEEN the two
        halves. In the delivered neohet artwork the inset labels are split over
        two lines with other OCR words between them ("Hetero" on one line,
        "clitic" several tokens later), so that pattern never matched. This
        version looks for the prefix as a whole word and the suffix as a whole
        word on the same or a nearby line; an intact `Heteroclitic` has no word
        boundary after `Hetero`, so it never matches.
        """
        lines = [ln for ln in (text or "").splitlines() if ln.strip()]
        if not lines:
            return False
        for i in range(3, max(4, len(term) - 2)):
            a, b = term[:i], term[i:]
            if len(a) < 3 or len(b) < 3:
                continue
            for j, line in enumerate(lines):
                if not re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])",
                                 line, re.I):
                    continue
                for k in range(j, min(len(lines), j + 8)):
                    if re.search(r"(?<![A-Za-z])" + re.escape(b) + r"(?![A-Za-z])",
                                 lines[k], re.I):
                        if k > j or re.search(r"\s", line):
                            return True
        return False

    def case_variant(term: str, text: str) -> bool:
        """True when a token matches `term` case-insensitively but NOT exactly.

        The old test was `re.search(term, text, re.I) is not None`, so ANY
        occurrence -- including the exact spelling -- counted as a case variant.
        That both fired on clean figures and, worse, was masked by the caller's
        `if term in text: continue`: one intact occurrence hid every split or
        mis-cased occurrence of the same term in the artwork.
        """
        distinctive = ("_" in term or any(ch.isdigit() for ch in term)
                       or (term.isupper() and 2 <= len(term) <= 8))
        if not distinctive:
            return False
        for m in re.finditer(r"(?<![A-Za-z0-9_])" + re.escape(term)
                             + r"(?![A-Za-z0-9_])", text or "", re.I):
            if m.group(0) != term:
                return True
        return False

    if not shutil.which("convert"):
        rows.append({
            "rule": "FMT-IM5", "severity": "low", "document": "-",
            "location": "figures",
            "evidence": "ImageMagick `convert` is not installed",
            "detail": ("the inverted/thresholded OCR pass was skipped: a split label "
                       "printed black-on-dark (the neohet inset case) may not be read; "
                       "install ImageMagick or inspect the artwork visually"),
            "fix": "manual", "protected": False, "tier": "advisory"})
    for p in paths:
        texts = _ocr_text_variants(Path(p))
        if texts is None:
            # The engine EXISTS (checked above), so None is a failed OCR read of
            # this file, never "the artwork has no label". Record the class as a
            # gap: a corrupt image otherwise produced "0 row(s) -- no label
            # finding" and exit 0, including under --strict.
            rows.append({
                "rule": "FMT-IM5", "severity": "low", "document": Path(p).name,
                "location": "artwork text",
                "evidence": "tesseract could not read the figure",
                "detail": ("the figure-label check (FMT-IM5) is a named gap for this "
                           "file: OCR failed (a corrupt/unsupported image or a failed "
                           "OCR invocation), so the labels were NOT examined"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-IM5")})
            continue
        seen = set()
        for term in terms:
            # The split/case checks must run even when an intact occurrence of
            # the same term exists elsewhere in the figure: `Heteroclitic` at
            # the top of the neohet artwork did not make the split
            # `Hetero`/`clitic` in the inset any less broken.
            for text in texts:
                # A short term split into two common words ("Het" + "Mut") is
                # usually an OCR line-wrap artifact in a legend, not a broken
                # label; the long manuscript terms are the class this rule owns.
                split = len(term) >= 10 and split_form(term, text)
                case = case_variant(term, text)
                if not split and not case:
                    continue
                why = ("the term is split across a line/space" if split
                       else "the term's letter case differs")
                key = (term, why)
                if key in seen:
                    continue
                seen.add(key)
                rows.append({
                    "rule": "FMT-IM5", "severity": "medium", "document": Path(p).name,
                    "location": "artwork text",
                    "evidence": (f"the figure prints a variant of {term!r}: {why}"
                                 + (" (an intact occurrence elsewhere does not repair "
                                    "the split one)" if split else "")),
                    "detail": ("a figure's own label must spell the manuscript's term "
                               "exactly; regenerate the artwork (OCR reads the delivered "
                               "raster, so this is what a reader sees)"),
                    "fix": "manual", "protected": False, "tier": tier_of("FMT-IM5")})
    return rows


# "shipped" is a delivery claim in any form; "deposited" only as a VERB ("the
# data were deposited"), because "the deposited code" is a normal adjective for
# code that lives in a repository the Data Availability statement locates.
AVAILABILITY_CLAIM_RE = re.compile(
    r"\bshipped\b|\b(?:was|were|is|are|has been|have been)\s+deposited\b", re.I)
AVAILABILITY_LOCATOR_RE = re.compile(
    r"https?://|doi:\s*10\.|\b10\.\d{4,9}/", re.I)
AVAILABILITY_FILE_RE = re.compile(
    r"\b[\w./-]+\.(?:tsv|csv|zip|pdf|docx|tex|bib|py|r|txt|json|xlsx?)\b", re.I)


def availability_claim_rows(para_texts: list, doc: str) -> list:
    """FMT-AV3: a claim that material was shipped/deposited, with no locator.

    The neohet supplement said its tables were "computed from the shipped
    per-candidate tables" while the Data Availability Statement said the tables
    were not in the repository; the submission carried neither. A reader cannot
    resolve "shipped" without a URL, DOI, accession or a file the submission
    carries. A sentence that names a real locator, a filename, or the
    corresponding-author route is accepted.
    """
    rows = []
    for idx, text in enumerate(para_texts or []):
        for sentence in re.split(r"(?<=[.!?])\s+", text or ""):
            if not AVAILABILITY_CLAIM_RE.search(sentence):
                continue
            # No fixed word-count floor: "Data were deposited." is a complete
            # claim with no locator. A bare group label ("Deposited data") does
            # not match the auxiliary-verb pattern above, so it is not a claim.
            if re.search(r"\bshipped\s+with\b", sentence, re.I):
                continue                      # "shipped with the tool" is a distribution fact
            if "from the corresponding author" in sentence.lower():
                continue
            if AVAILABILITY_LOCATOR_RE.search(sentence):
                continue
            if AVAILABILITY_FILE_RE.search(sentence):
                continue
            rows.append({
                "rule": "FMT-AV3", "severity": "medium", "document": doc,
                "location": f"p{idx}",
                "evidence": " ".join(sentence.split())[:160],
                "detail": ("the sentence claims material was shipped/deposited but names no "
                           "URL, DOI, accession, submitted file or corresponding-author route; "
                           "a reader cannot resolve it. Name the locator the submission "
                           "carries, or say the material is available from the authors"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-AV3")})
    return rows


def _page_field_range(text: str) -> bool:
    """True when a digits-hyphen-digits span in `text` sits in the PAGE field.

    A bold reference TITLE can legitimately contain a numeric range ("2-3
    doses"); only a range in the bibliographic page field (after the journal /
    volume punctuation, e.g. `12: 345-367`, `12(3), 45-67`) is the rendered-
    bibliography defect FMT-T6h reports.
    """
    stripped = (text or "").strip()
    # A run that IS the page field (`1-9`, `pp. 345-367`): the range carries no
    # title words at all.
    if re.fullmatch(r"(?:pp?\.\s*)?\d+\s*[-\u2013]\s*\d+", stripped, re.I):
        return True
    for m in re.finditer(r"\d+\s*[-\u2013]\s*\d+", text or ""):
        before = text[:m.start()]
        if re.search(r"[;:,]\s*(?:[A-Za-z]+\s+)?\d{0,4}\s*[:(]?\s*$", before):
            return True
    return False


def reference_bold_rows(xml: str, styles: dict, doc: str) -> list:
    """FMT-T6h: a bibliography bold run covers a year or a page range."""
    rows = []
    _paras = paragraphs(xml or "")
    ref_flags = _reference_para_flags(_paras)
    for idx, (_p0, _p1, para) in enumerate(_paras):
        if not ref_flags[idx]:
            continue
        style = para_style(para)
        for r in runs(para):
            text = text_of(r[2]).strip()
            if not text or not run_is_bold(styles, style, r[2]):
                continue
            if re.search(r"\(\d{4}[a-z]?\)", text) or _page_field_range(text):
                rows.append({
                    "rule": "FMT-T6h", "severity": "medium", "document": doc,
                    "location": f"p{idx}",
                    "evidence": f"bold run over a year/page range: {text[:60]!r}",
                    "detail": ("the house style bolds the volume only; a field result that "
                               "bolds the year or the page range is a rendered-bibliography "
                               "defect (fix the CSL/field, then refresh; a submission copy "
                               "may be unlinked and repaired)"),
                    "fix": "style-field", "protected": True, "tier": tier_of("FMT-T6h")})
    return rows


# ---------------------------------------------------------------------------
# CROSS-SURFACE CLAIMS AND ARGUMENT-LEVEL LOGIC (2026-10-19)
#
# The round-2 winners passed every sentence-local rule while shipping claims
# that contradict another paragraph or another submitted document:
#   * neohet: "every parental antigen is ... a held-out antigen" vs the same
#     Methods' "the parental peptides themselves were not screened";
#   * neohet: the supplement's "shipped per-candidate tables" vs Data
#     Availability's "not part of that repository";
#   * CNB: the Reporting Summary's "no overlap" vs Methods' overlapping
#     threshold selection; "no manual scoring" vs the descriptive HG008 read;
#   * CNB: "the near-invariance described above" with no such description, and
#     "negligible" residual aneuploidy vs "does not establish ... negligible".
# These functions enumerate the PAIR, not a verdict: a session must reconcile
# the two quotes, and the audit can drop the pair with evidence.
# ---------------------------------------------------------------------------

_CLAIM_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")
_CLAUSE_SPLIT = re.compile(r"[.;:!?]")
# `n't` needs no leading word boundary (the "n" follows a letter in "isn't");
# with `\b(?:...|n't)\b` the contraction branch could never match at all.
_NEGATION_RE = re.compile(
    r"\b(?:not|no|none|never|without|neither|nor|cannot)\b"
    r"|n['\u2019]t\b", re.I)


def _claim_sentences(text: str) -> list:
    return [s.strip() for s in _CLAIM_SENT_SPLIT.split(text or "") if s.strip()]


def _affirmative_at(sentence: str, start: int) -> bool:
    """True when the sentence/clause before `start` carries no negation.

    The claim/logic regexes describe positive shapes ("shipped ...",
    "tests whether ..."), but a negative sentence contains the same words:
    "We have not shipped the per-candidate tables" matched the positive
    `shipped` pattern and paired with its own negation as a contradiction.
    A negation in the SAME sentence or clause (before `;`/`:` or a sentence
    boundary) means the predicate is not affirmative, so the positive-shape
    pattern must not fire. The sentence boundary matters for the paragraph-level
    `_EXPECT_IMPLIES_RE`: a negation in an EARLIER sentence must not suppress a
    later affirmative one.
    """
    prefix = _CLAUSE_SPLIT.split(sentence[:start])[-1]
    return not _NEGATION_RE.search(prefix)


def _claim_find(docs: list, pattern: str) -> list:
    """[(doc, sentence)] for every AFFIRMATIVE sentence matching `pattern`."""
    hits = []
    rx = re.compile(pattern, re.I)
    for name, text in docs or ():
        for sentence in _claim_sentences(text):
            m = rx.search(sentence)
            if m and _affirmative_at(sentence, m.start()):
                hits.append((name, sentence))
    return hits


def claim_contradiction_rows(docs: list) -> list:
    """J6/FMT-AV4: opposite claims on two surfaces (or two paragraphs).

    `docs` is [(document_name, full_text)].  Only pairs whose SUBJECT is the
    same are reported: a positive pattern and its negation are matched
    independently, and a row carries both sentences and both documents.  The
    function is deliberately narrow -- every pattern below is a claim shape
    that actually shipped -- so it does not turn ordinary hedging into a
    contradiction.
    """
    rows = []
    docs = [(str(n), str(t)) for n, t in (docs or ()) if t]

    def add(rule, pos_name, pos_pat, neg_name, neg_pat, detail):
        pos = _claim_find(docs, pos_pat)
        neg = _claim_find(docs, neg_pat)
        if not pos or not neg:
            return
        a_name, a_sent = pos[0]
        b_name, b_sent = neg[0]
        # The same sentence is not a pair (a sentence can quote both sides).
        if a_name == b_name and a_sent == b_sent:
            return
        rows.append({
            "rule": rule, "severity": "high" if rule in ("J6-CONTRADICTION", "FMT-AV4")
            else "medium", "document": f"{a_name} + {b_name}",
            "location": "cross-surface claim",
            "evidence": f"A: {a_sent[:220]!r} || B: {b_sent[:220]!r}",
            "detail": detail,
            "fix": "manual", "protected": False, "tier": tier_of(rule)})

    add("J6-CONTRADICTION",
        "held-out", r"\b(?:every|all|the)\s+parental\s+antigens?\b[^.]{0,80}\bheld[-\s]?out\b",
        "not-screened", r"\bparental\s+peptides?\b[^.]{0,100}\bnot\s+screened\b"
        r"|\bnot\s+screened\b[^.]{0,100}\bparental\b",
        ("the paper says the parents are held-out and also that the parents were not "
         "screened against the training pool. A held-out claim needs a parent-overlap "
         "check; if there is none, use the structural within-parent argument instead"))
    add("FMT-AV4",
        "shipped", r"\bshipped\b[^.]{0,60}\b(?:per-candidate|benchmark|tables?|data|results?)\b",
        "not-in-repo", r"\bnot\s+part\s+of\b[^.]{0,80}\b(?:repository|resource)\b"
        r"|\bavailable\s+from\s+the\s+corresponding\s+author\b",
        ("a submitted surface says the material was shipped while another says it is not "
         "in the repository/only available from the authors. Use ONE route: the shipped "
         "file, a public locator, or the corresponding-author sentence, never two"))
    add("J6-CONTRADICTION",
        "no-overlap", r"\bno\s+overlap\s+between\b",
        "overlap-eval", r"\boverlap(?:s|ped|ping)?\s+the\s+evaluation\s+set\b",
        ("the Reporting Summary says parameter selection and evaluation do not overlap, "
         "while the Methods say the selection data are among the evaluated datasets. "
         "Either disclose the overlap in both places or rerun held out"))
    add("J6-CONTRADICTION",
        "no-manual", r"\bno\s+manual\s+scoring\b|\bno\s+manual\s+scoring\s+or\s+subjective\b",
        "manual-read", r"\bqualitative\s+reading\b|\bdescriptive\s+visual\s+reading\b"
        r"|\bvisual\s+reading\b|\bdescriptive\s+comparison\b",
        ("the form says there was no manual scoring/subjective assessment, while the "
         "manuscript describes a descriptive visual reading. Disclose the manual read "
         "or replace it with a pre-specified statistic"))
    add("J6-CONTRADICTION",
        "negligible", r"\bare\s+negligible\s+relative\s+to\b",
        "not-negligible", r"\bnot\s+establish\s+that\b[^.]{0,80}\bnegligible\b",
        ("the design premise calls residual aneuploidy/CNP negligible while the Results "
         "say the data do not establish that it is. Qualify the premise or report the "
         "correction as a limitation"))
    add("FMT-T9A",
        "near-invariance", r"\bnear-invariance\s+described\s+above\b",
        "variability", r"\bmetric-?\s+and\s+caller-specific\b|\bvariability\b",
        ("'the near-invariance described above' has no antecedent: the surrounding result "
         "describes metric- and caller-specific variability. Name the actual result or "
         "delete the phrase"))
    return rows


_NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                 "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_COUNT_CLAIM_RE = re.compile(
    r"\bthe\s+(two|three|four|five|six|seven|eight|nine|ten)\s+([a-z][a-z-]{2,})\s+are\b",
    re.I)
_METRIC_ID_RE = re.compile(
    r"\b(?:intCN_[A-Za-z_]+|nonintCN_[A-Za-z_]+|CN_[A-Za-z_]+|breakpoint_[A-Za-z_]+)\b")


def count_claim_rows(paras: list) -> list:
    """FMT-CN1: 'The six metrics are ...' but fewer than six are enumerated.

    The CNB Fig. 2 legend listed five metric ids under a 'six metrics' lead.
    The rule only fires when the sentence itself names metric ids; a count
    sentence whose items are ordinary words is left to the reviewer.
    """
    rows = []
    for text in paras or ():
        for sentence in _claim_sentences(text):
            m = _COUNT_CLAIM_RE.search(sentence)
            if not m:
                continue
            want = _NUMBER_WORDS.get(m.group(1).lower())
            ids = list(dict.fromkeys(_METRIC_ID_RE.findall(sentence)))
            if want and ids and len(ids) < want:
                rows.append({
                    "rule": "FMT-CN1", "severity": "medium", "document": "-",
                    "location": "document",
                    "evidence": (f"{m.group(0)!r} enumerates {len(ids)} metric id(s): "
                                 f"{', '.join(ids) or '(none)'}"),
                    "detail": (f"the sentence says {want} items but names {len(ids)}; "
                               "either add the missing item or correct the count"),
                    "fix": "manual", "protected": False, "tier": tier_of("FMT-CN1")})
    return rows


_LOGIC_PATTERNS = (
    (r"\btests?\s+whether\b[^.]{0,160}\bbecause\b", "FMT-T9L",
     "a test whose 'because' clause asserts the premise it is supposed to test"),
    (r"\binvert(?:ing|s|ed)?\s+the\s+downsampling\b", "FMT-T9L",
     "the method downsamples and merges; it does not invert a downsampling"),
    (r"\b(?:benchmark|callers?|scores?)\b[^.]{0,120}\bwill\s+be\s+flagged\s+as\b"
     r"|\bwill\s+be\s+flagged\s+as\b[^.]{0,120}\b(?:benchmark|callers?|scores?)\b", "FMT-T9L",
     "'flagged' by what? the benchmark scores callers; it has no flag mechanism"),
    (r"\bwhich\s+it\s+needs\b", "FMT-T9L",
     "'which' has more than one possible antecedent"),
    (r"\baccompanied\s+chiefly\s+by\b|\bchiefly\s+accompanied\s+by\b", "FMT-T9L",
     "the adverb has no clear verb to modify; say what is associated with what"),
    (r"\bapproximately\s+any\b", "FMT-T9U",
     "'approximately any' is an undefined quantifier"),
    (r"\bmetric-dependent\b", "FMT-T9U",
     "'metric-dependent' is undefined (which metric? which set?)"),
    (r"\bpurity\s+floor\b", "FMT-T9U",
     "'purity floor' is a coined term; define it or use the plain description"),
)
_LIMITATIONS_RE = re.compile(
    r"\bthis\s+study\s+has\s+the\s+following\s+limitations\b[\s\S]{0,80}\bfirst\b", re.I)
_EXPECT_IMPLIES_RE = re.compile(
    r"\b(?:we\s+)?(?:therefore\s+)?expected?\b[\s\S]{0,260}\bwhich\s+implies\b", re.I)
_THEREFORE_OPEN_RE = re.compile(r"^\s*we\s+therefore\b", re.I)
_CAUSAL_CUE_RE = re.compile(
    r"\b(?:because|since|thus|hence|so|as\s+a\s+result|therefore|accordingly)\b", re.I)


def logic_rows(paras: list, is_ref: list = None) -> list:
    """FMT-T9L/T9U: deterministic argument-level defects.

    Each row carries the sentence and a one-line explanation.  The patterns are
    the shapes that shipped in the CNB/neohet round-2 winners; they are
    questions for the reviser, not a style preference.
    """
    rows = []
    is_ref = list(is_ref or [False] * len(paras))
    for i, text in enumerate(paras or ()):
        if i < len(is_ref) and is_ref[i]:
            continue
        for pattern, rule, why in _LOGIC_PATTERNS:
            for sentence in _claim_sentences(text):
                m = re.search(pattern, sentence, re.I)
                if m and _affirmative_at(sentence, m.start()):
                    rows.append({
                        "rule": rule, "severity": "medium", "document": "-",
                        "location": f"p{i}",
                        "evidence": sentence[:220],
                        "detail": why + "; rewrite the sentence so the claim and its "
                                  "evidence are in the right order",
                        "fix": "manual", "protected": False, "tier": tier_of(rule)})
                    break
        _expect = _EXPECT_IMPLIES_RE.search(text or "")
        if _expect and _affirmative_at(text or "", _expect.start()):
            rows.append({
                "rule": "FMT-T9L", "severity": "medium", "document": "-",
                "location": f"p{i}",
                "evidence": _first_marker_sentence(
                    text or "", re.compile(r"which\s+implies", re.I)),
                "detail": ("an expectation ('we expected ...') is offered as evidence "
                           "('which implies ...'); state the observed result and its "
                           "implication separately"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-T9L")})
        if _LIMITATIONS_RE.search(text or ""):
            rows.append({
                "rule": "FMT-T9L", "severity": "low", "document": "-",
                "location": f"p{i}",
                "evidence": _first_marker_sentence(
                    text or "", re.compile(r"this\s+study\s+has\s+the\s+following", re.I)),
                "detail": ("formulaic 'the following limitations. First...' enumeration; "
                           "name the limitation in the sentence instead of counting it"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-T9L")})
        # A paragraph that opens "We therefore" needs a premise in the paragraph
        # before it; the CNB Results opened one after a publication-year remark.
        if i and _THEREFORE_OPEN_RE.match(text or ""):
            prev = paras[i - 1] if i - 1 < len(paras) else ""
            # A "We therefore ..." at a section open has no premise at all; the
            # same words mid-section usually follow an argument the previous
            # paragraph just made (the neohet "We therefore do not claim" case).
            if (len((prev or "").split()) <= 10
                    and not _CAUSAL_CUE_RE.search(prev or "")):
                rows.append({
                    "rule": "FMT-T9L", "severity": "medium", "document": "-",
                    "location": f"p{i}",
                    "evidence": (text or "").strip()[:220],
                    "detail": ("the paragraph opens with 'We therefore' but the previous "
                               "paragraph states no premise; add the premise or drop the "
                               "connective"),
                    "fix": "manual", "protected": False, "tier": tier_of("FMT-T9L")})
        # "the X described above" requires an earlier X.
        for m in re.finditer(r"\bthe\s+([a-z][a-z-]{3,})\s+described\s+above\b",
                             text or "", re.I):
            term = m.group(1)
            before = "\n".join(paras[:i]) + "\n" + (text or "")[:m.start()]
            if len(re.findall(r"\b" + re.escape(term) + r"\b", before, re.I)) <= 0:
                rows.append({
                    "rule": "FMT-T9A", "severity": "medium", "document": "-",
                    "location": f"p{i}",
                    "evidence": (text or "")[max(0, m.start() - 80):m.end() + 80],
                    "detail": (f"the phrase points at {term!r} 'described above', but that "
                               "term does not occur in the preceding text"),
                    "fix": "manual", "protected": False, "tier": tier_of("FMT-T9A")})
    return rows


_SCI_P_RE = re.compile(
    # The mantissa is bounded: an unbounded `[\d.]+` backtracks once per
    # character on a long digit run with no exponent (5.5 s for 20k digits in
    # a table cell). 64 characters covers any real mantissa.
    r"(?P<mant>[\d.]{1,64})\s*(?:"
    r"(?:[×x]|\\times)\s*10\s*\^?\s*\{?\s*(?P<sign>[+−-])?\s*(?P<exp>\d+)\s*\}?"
    r"|[eE](?P<sign2>[+−-])?(?P<exp2>\d+))")
_PLAIN_P_RE = re.compile(r"^(?P<p>\d+(?:\.\d+)?)$")


def _parse_p(token: str) -> float | None:
    token = (token or "").strip()
    m = _SCI_P_RE.search(token)
    if m:
        try:
            exp = int(m.group("exp") or m.group("exp2") or 0)
            if (m.group("sign") or m.group("sign2")) in ("−", "-"):
                exp = -exp
            # A crafted table cell can carry an exponent like 10^99999: the
            # power itself is a huge int and float() raises OverflowError,
            # which used to escape the whole package scan instead of yielding
            # FMT-X1. Bound the exponent and catch the conversion as well.
            if exp > 308:
                return None
            return float(m.group("mant")) * (10 ** exp)
        except (TypeError, ValueError, OverflowError):
            return None
    m = _PLAIN_P_RE.match(token)
    return float(m.group("p")) if m else None


def stats_floor_rows(paras: list) -> list:
    """FMT-ST1: a Holm-adjusted p below the floor implied by its family size.

    For a two-sided Wilcoxon signed-rank test on n pairs the smallest attainable
    RAW p is 2/2^n. A Holm-adjusted p is only ever >= its raw p, so the floor
    for ONE row is 2/2^n — NOT m * 2/2^n. The older rule multiplied by the
    family size and treated the n=9 rows as if they were the smallest p in the
    family: it reported a 0.0742 "floor" for Table S3 and flagged valid rows
    (the 2026-11-30/12-01 finding was retracted by the review audit). The
    parser is conservative -- it only runs when the text says "single pooled
    family" and at least five rows parse.
    """
    text = "\n".join(str(p or "") for p in (paras or ()))
    if not re.search(r"single\s+pooled\s+family", text, re.I):
        return []
    if not re.search(r"Holm", text, re.I):
        return []
    rows = []
    parsed = []
    for line in text.splitlines():
        if not re.search(r"\b\d{1,3}\b|\bnone\b", line):
            continue
        # PDF layout: Method ... 19 9 0.030 1.00 [...]
        # The family/test-count column is any number (the old literal 10|none
        # skipped a 19-test family entirely); the value itself is not used --
        # the caption's stated family size drives the floor.
        m = re.search(
            r"\b(?P<cap>\d{1,3}|none)\s+(?P<n>\d{1,3})\s+"
            r"(?P<p>\d+(?:\.\d+)?(?:\s*[×x]\s*10\s*[+−-]?\s*\d+|[eE][+−-]?\d+)?)\b", line)
        if not m:
            # LaTeX: Method & 19 & 9 & \textbf{0.030} & ...
            m2 = re.search(
                r"&\s*(?P<cap>\d{1,3}|none)\s*&\s*(?P<n>\d{1,3})\s*&\s*"
                r"(?:\\textbf\{)?(?P<p>\d+(?:\.\d+)?(?:\s*\\times\s*10\^\{?[+−-]?\d+\}?|[eE][+−-]?\d+)?)",
                line)
            if not m2:
                continue
            m = m2
        try:
            n = int(m.group("n"))
        except (TypeError, ValueError):
            continue
        p = _parse_p(m.group("p"))
        if p is None or n < 5:
            continue
        parsed.append((n, p, line.strip()[:120]))
    if len(parsed) < 5:
        return []
    # The caption's own family size wins when it states one; otherwise the
    # rows that parsed ARE the family. Never call a fallback "stated".
    stated = re.search(r"(?i)\b(\d{1,3})[-\s]+tests?[-\s]+family\b", text)
    if stated is None:
        stated = re.search(r"(?i)\bfamily\s+of\s+(\d{1,3})\b", text)
    family = int(stated.group(1)) if stated else len(parsed)
    for n, p, line in parsed:
        # The smallest attainable raw p for n pairs; a Holm-adjusted p cannot
        # be below it. The family size does not raise this row-level floor.
        floor = 2.0 / (2 ** n)
        # A table rounds its p (1.81e-5 vs the exact 1.812e-5); a 2% relative
        # tolerance accepts the rounding.
        if p < floor - max(1e-12, floor * 0.02):
            rows.append({
                "rule": "FMT-ST1", "severity": "high", "document": "-",
                "location": "table caption/rows",
                "evidence": (f"n={n}, p={p:.3g}; the smallest attainable raw p for "
                             f"{n} pairs is {floor:.3g} ({line!r})"),
                "detail": ("the reported p is below the smallest value its own test "
                           "can produce (the caption states a Holm-adjusted family of "
                           f"{family}); check the row's n or the p, do not hand-edit "
                           "a single p"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-ST1")})
    return rows


# Only the Materials & experimental systems FIELDS that take a Yes/No/n-a
# answer. "Methods", "Human participants" and "Reporting on sex and gender" are
# section headings whose answers are prose, not fields; treating them as fields
# produced six false rows on the first CNB run.
_RS_LABELS = (
    "antibodies", "eukaryotic cell lines", "palaeontology and archaeology",
    "animals and other organisms", "clinical data", "dual use research of concern",
    "plants", "chip-seq", "flow cytometry", "mri", "functional magnetic",
    "electrophysiology", "neurological disease",
)


def reporting_summary_gap_rows(text: str) -> list:
    """FMT-SR1: a Reporting Summary section label with no answer.

    The CNB form prints 'Eukaryotic cell lines Involved in the study' and then
    the next section, with no Yes/No/n-a. This is a required field, not a
    styling difference.
    """
    lines = [ln.strip() for ln in (text or "").splitlines()]
    rows = []
    for i, line in enumerate(lines):
        low = line.lower()
        # The field label opens the line ("Eukaryotic cell lines Involved in the
        # study"); a prose mention of "Methods" mid-sentence is not a field.
        label = next((lab for lab in _RS_LABELS if low.startswith(lab)), "")
        if not label:
            continue
        # An answer may be on the same line after the label.
        tail = low.split(label, 1)[1].strip(" :-")
        answered = bool(re.match(r"^(?:yes|no|n/?a|not applicable)\b", tail))
        if not answered:
            j = i + 1
            while j < len(lines) and not lines[j]:
                j += 1
            if j < len(lines) and not any(lines[j].lower().lstrip().startswith(lab)
                                          for lab in _RS_LABELS):
                answered = bool(re.match(
                    r"^(?:yes|no|n/?a|not applicable)\b", lines[j].lower()))
        if not answered:
            rows.append({
                "rule": "FMT-SR1", "severity": "medium", "document": "-",
                "location": f"line {i + 1}",
                "evidence": line[:160] or label,
                "detail": ("a Reporting Summary section has no Yes/No/n-a answer; the form "
                           "is a submitted document and an unanswered required field is a "
                           "completeness defect. Fill the answer and re-export"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-SR1")})
    return rows


def legend_claim_rows(paras: list) -> list:
    """FMT-LG1/FMT-LG2: a legend that argues or that mixes connectives."""
    rows = []
    for text in paras or ():
        t = text or ""
        if not re.match(r"^\s*(?:Fig\.?|Figure)\s*[A-Z]?\d+", t, re.I):
            continue
        # The title of a quantitative figure may state its result; the class is
        # a DESCRIPTIVE panel whose legend argues the paper's conclusion
        # ("This pattern is consistent with Ginkgo's leading overall balance").
        if re.search(r"\bconsistent\s+with\b[^.]{0,100}\b(?:leading|best|outperform)",
                     t, re.I) and not re.search(
                r"\b(?:p\s*[<=>]|statistic|descriptive|descriptively)\b", t, re.I):
            rows.append({
                "rule": "FMT-LG1", "severity": "medium", "document": "-",
                "location": "legend",
                "evidence": t[:220],
                "detail": ("the legend asserts a comparative/conclusion claim from a "
                           "descriptive panel; report what the panel shows and keep the "
                           "ranking claim in Results, or name the statistic"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-LG1")})
        if re.search(r"from\s+top\s+to\s+bottom", t, re.I) and re.search(
                r"\b(?:below\s+them|this\s+is\s+followed\s+by|next,?)\b", t, re.I):
            rows.append({
                "rule": "FMT-LG2", "severity": "low", "document": "-",
                "location": "legend",
                "evidence": t[:220],
                "detail": ("one enumeration uses several connectives ('from top to "
                           "bottom', 'below them', 'this is followed by'); use one"),
                "fix": "manual", "protected": False, "tier": tier_of("FMT-LG2")})
    return rows


def repair_layout_package(src: Path, out: Path, policy: dict = None) -> dict:
    """Mechanical layout repair: FMT-TB4/TB5 (table widths) and FMT-S10 (PAGE fields).

    Writes `out` with only the affected XML parts changed, verifies the visible
    text of the body is unchanged, and re-scans the result. Returns a report.
    """
    src, out = Path(src), Path(out)
    policy = dict(POLICY_DEFAULTS, **(policy or {}))
    report = {"source": str(src), "output": str(out), "changes": [], "remaining": [],
              "ok": False}
    # A non-regular source (FIFO/socket/device) wedges ZipFile(); a symlinked or
    # input-equal destination let a "clean" repair overwrite the linked target
    # outside the package. Both are input/output errors, reported not raised.
    problem = _input_file_problem(src) or _output_path_problem(out, [src])
    if problem:
        report["error"] = f"refusing this repair: {problem}"
        return report
    try:
        with zipfile.ZipFile(src) as z:
            problem = _docx_zip_problem(z) or _docx_duplicate_member_problem(z)
            if problem:
                raise ValueError(problem)
            names = z.namelist()
            data = {}
            for n in names:
                # Same bounded descriptor read as fix_package/analyse_package:
                # a forged central-directory size must not inflate a whole
                # member before the CRC check.
                raw = _docx_part_bytes(z, n)
                if n.lower().endswith((".xml", ".rels")):
                    problem = _docx_entity_problem(raw, n)
                    if problem:
                        raise ValueError(problem)
                data[n] = raw
            styles = parse_styles(z)
    except (OSError, zipfile.BadZipFile, ET.ParseError, RuntimeError,
            NotImplementedError, UnicodeDecodeError, ValueError, zlib.error,
            EOFError) as exc:
        # An unsupported compression method or a malformed part is an unreadable
        # package like any other, never a traceback out of a documented command.
        report["error"] = f"unreadable DOCX package: {exc}"
        return report
    if "word/document.xml" not in data:
        report["error"] = "no word/document.xml"
        return report

    def visible(xml_text: str) -> str:
        return "\n".join(text_of(p[2]) for p in paragraphs(xml_text))

    # A legal UTF-16 main part is accepted by scan/fix; decoding it as UTF-8
    # here reported the same package as unreadable (F078).
    doc_xml, doc_encode = _ooxml_part_codec(data["word/document.xml"])
    # A malformed main part is an unreadable package (the scanner/validator
    # likewise report FMT-X1): the regex rules below tolerate broken XML and
    # would otherwise "repair" a document Word cannot open.
    try:
        ET.fromstring(doc_xml)
    except ET.ParseError as exc:
        report["error"] = f"unreadable DOCX package: {exc}"
        return report
    before_text = visible(doc_xml)
    rows = table_layout_rows(doc_xml, styles, src.name, policy)
    edits = table_layout_fixes(doc_xml, rows)
    if edits:
        new_doc = apply_edits(doc_xml, edits)
        if visible(new_doc) == before_text:
            data["word/document.xml"] = doc_encode(new_doc)
            report["changes"].append(f"rewrote the column grid of {len(edits)} table(s) "
                                     f"from their cell widths")
        else:
            report["error"] = "table repair would change visible text; refused"
            return report
    referenced_aux = referenced_header_footer_parts(data, doc_xml)
    for name in names:
        if not re.match(r"word/(?:header|footer)[A-Za-z0-9_\-]*\.xml$", name):
            continue
        if name not in referenced_aux:
            # An orphan part is not printed; repairing it contradicts the
            # referenced-only policy the scanner and `fix` already follow.
            continue
        part, part_encode = _ooxml_part_codec(data[name])
        part_edits = page_field_fixes(part)
        if part_edits:
            data[name] = part_encode(apply_edits(part, part_edits))
            report["changes"].append(f"removed {len(part_edits)} duplicate PAGE field "
                                     f"paragraph(s) from {name}")
    if not report["changes"]:
        # The command's contract is "write the repaired package to --out", so a
        # clean input still produces an output. Returning without writing one
        # made `repair-layout FILE --out OUT` print "verified: OUT" and exit 0
        # with no file there (a downstream fix/publish step then read nothing
        # or a stale file). A byte-for-byte copy preserves the no-change proof;
        # it is written through mkstemp+os.replace (NOT shutil.copy2, which
        # followed a pre-planted symlink at `out` and overwrote its target).
        try:
            _atomic_write_bytes(out, src.read_bytes())
        except OSError as exc:
            report["error"] = f"could not write the repaired copy: {exc}"
            return report
        # A no-change run must still VERIFY every rule the command owns: a
        # referenced header/footer with duplicate PAGE fields is a manual
        # FMT-S10 row, and returning only the table rows reported "verified"
        # with that defect intact.
        remaining_page = []
        for name in names:
            if not re.match(r"word/(?:header|footer)[A-Za-z0-9_\-]*\.xml$", name):
                continue
            if name not in referenced_aux:
                continue
            remaining_page += [r for r in page_field_rows(
                [(name, _ooxml_part_codec(data[name])[0])], out.name)
                if r.get("rule") == "FMT-S10"]
        report["remaining"] = list(rows) + remaining_page
        # `ok` is the command's verified-clean signal: a mechanical row the
        # repair could not fix (no edits produced) must not report success.
        report["ok"] = not report["remaining"]
        return report
    # The documented contract is a report with ok:false on a write failure, not
    # a traceback out of `repair-layout` (F46). The random sibling makes the
    # temp name unpredictable; it is removed on every failure path.
    tmp = out.with_name(f".{out.name}.{os.getpid()}.{os.urandom(6).hex()}.tmp")
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for name in names:
                z.writestr(name, data[name])
        os.replace(tmp, out)
        # Re-scan the written copy: only the fixed rows may be left.
        with zipfile.ZipFile(out) as z:
            out_doc = ooxml_part_text(z.read("word/document.xml"))
            out_styles = parse_styles(z)
            rels_name = "word/_rels/document.xml.rels"
            targets = {}
            if rels_name in z.namelist():
                rels_xml = ooxml_part_text(z.read(rels_name))
                for rel in _rels_entries(rels_xml):
                    # `_rels_entries` already reduces `Type` to its last path
                    # segment ("header"/"footer"), so test that short form: a
                    # `Type.endswith("/header")` test is always false here and
                    # silently skipped the post-repair FMT-S10 re-scan (R01).
                    typ = str(rel.get("type") or "")
                    if rel.get("id") and typ in ("header", "footer"):
                        tgt = str(rel.get("target") or "").lstrip("/").replace("\\", "/")
                        targets[rel["id"]] = (tgt if tgt.startswith("word/")
                                              else "word/" + tgt)
            prefixes = _rel_prefixes(out_doc) or {"r"}
            ref_ids = []
            for m in re.finditer(r"<w:(?:header|footer)Reference\b[^>]*>", out_doc):
                rid = _attached_template_rid(m.group(0), prefixes)
                if rid:
                    ref_ids.append(rid)
            aux = [(targets[rid], ooxml_part_text(z.read(targets[rid])))
                   for rid in ref_ids if rid in targets and targets[rid] in z.namelist()]
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError) as exc:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        report["error"] = f"could not write/verify the repaired package: {exc}"
        report["ok"] = False
        return report
    left = [r for r in table_layout_rows(out_doc, out_styles, out.name, policy)
            if r.get("rule") in ("FMT-TB4", "FMT-TB5")]
    left += [r for r in page_field_rows(aux, out.name) if r.get("rule") == "FMT-S10"]
    report["remaining"] = left
    report["ok"] = not left
    return report

def cmd_scan_figures(args) -> int:
    """FMT-IM5 over one or more figure files."""
    terms = []
    if getattr(args, "terms", None):
        terms = [x.strip() for x in re.split(r"[,;]", args.terms) if x.strip()]
    texts = []
    from_docx = list(getattr(args, "from_docx", None) or [])
    for f in from_docx:
        problem = _input_file_problem(f)
        if problem:
            log(f"error: cannot read {f}: {problem}")
            return 2
        try:
            with zipfile.ZipFile(f) as z:
                problem = _docx_zip_problem(z)
                if problem:
                    raise OSError(problem)
                xml = ooxml_part_text(_docx_xml_part_guarded(z, "word/document.xml"))
            # Validate before the regex `paragraphs` reader: it tolerates a
            # truncated tag, so a malformed DOCX silently yielded an EMPTY term
            # source and the scan proceeded with no vocabulary terms, exit 0.
            ET.fromstring(xml)
            texts.append("\n".join(text_of(p[2]) for p in paragraphs(xml)))
        except (OSError, zipfile.BadZipFile, KeyError, RuntimeError,
                NotImplementedError, ET.ParseError, zlib.error, EOFError) as e:
            # ZipFile.read raises NotImplementedError for an unsupported
            # compression method and RuntimeError for an ENCRYPTED entry: both
            # escaped `main()` as a traceback while every sibling reader already
            # caught them (F028). The documented exit is this exit-2 report.
            log(f"error: cannot read {f}: {e}")
            return 2
    if texts:
        terms = vocabulary_terms(texts) + terms
    paths = []
    for p in args.paths:
        p = Path(p)
        if p.is_dir():
            # A symlinked image inside a package directory is not package
            # artwork: reading it supplied outside labels/vocabulary (F49).
            # Stage scratch under work/ and the evidence areas are not
            # submission figures, matching scan_paths/validate_paths (F32).
            paths += [q for q in sorted(p.rglob("*"))
                      if q.is_file() and not q.is_symlink()
                      and q.suffix.lower() in (".png", ".jpg", ".jpeg",
                                               ".tif", ".tiff")
                      and not any(part == "work" or is_evidence_part(part)
                                  for part in (q.relative_to(p).parts[:-1]
                                               if q.is_relative_to(p) else ()))]
        elif not p.is_symlink() and p.is_file():
            # An explicitly named NON-IMAGE file is an input error, not a figure
            # whose labels were found correct: only the four OCR-able suffixes
            # are figures (the empty-directory case is refused below).
            if p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
                log(f"error: not a figure file (expected .png/.jpg/.jpeg/.tif/.tiff): {p}")
                return 2
            paths.append(p)
        elif p.exists():
            log(f"error: not a regular file: {p}")
            return 2
        else:
            log(f"error: no such file or directory: {p}")
            return 2
    if not paths:
        # "0 figure file(s); 0 row(s) -- no label finding" read as a clean
        # FMT-IM5 pass on a directory that held no figure. Nothing was read.
        print("figure-label scan: not checked -- no figure (.png/.jpg/.jpeg/.tif/.tiff) "
              "under " + ", ".join(str(p) for p in args.paths))
        return 2
    rows = figure_label_rows(paths, terms)
    out = {"files": [str(p) for p in paths], "terms": terms, "rows": rows,
           "by_rule": dict(Counter(r["rule"] for r in rows))}
    if args.json:
        problem = _write_report(
            args.json, out,
            protected=list(paths) + [Path(f) for f in from_docx],
            protected_dirs=[Path(p) for p in args.paths if Path(p).is_dir()])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    # A FIGURE-LABEL summary, never `format_note`: with zero rows that helper
    # prints "OOXML formatting: clean (no structural/typographic findings)", so a
    # figure-label scan that found nothing claimed a formatting pass it never
    # ran.
    print(f"figure-label scan: {len(paths)} figure file(s); {len(rows)} row(s)"
          + ("" if rows else " -- no label finding (a formatting pass is a different scan)"))
    for r in rows:
        print(f"  [{r['severity']:6s}] {r['rule']:9s} {r['document']}  {r['evidence'][:100]}")
    return 1 if (args.strict and rows) else 0


def cmd_repair_layout(args) -> int:
    """FMT-TB4/TB5 + FMT-S10 mechanical repair, with a verification re-scan."""
    policy = load_policy(args.policy)
    src, out = Path(args.file), Path(args.out)
    if src.resolve() == out.resolve():
        log("error: --out must differ from the input")
        return 2
    problem = _input_file_problem(src)
    if problem:
        log(f"error: cannot read {src}: {problem}")
        return 2
    problem = _output_path_problem(out, [src, args.policy])
    if problem:
        log(f"error: refusing to write --out: {problem}")
        return 2
    if args.json:
        problem = _output_path_problem(Path(args.json), [src, out, args.policy])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    rep = repair_layout_package(src, out, policy)
    if args.json:
        problem = _write_report(args.json, rep,
                                protected=[src, out, args.policy])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    for c in rep.get("changes") or []:
        log(f"  [fixed] {c}")
    for r in rep.get("remaining") or []:
        log(f"  [left]  {r['rule']} {r['location']}: {r['evidence'][:100]}")
    if not rep.get("ok"):
        log(f"error: {rep.get('error') or 'layout repair left findings; see the report'}")
        return 1
    log(f"layout repair verified: {out}")
    return 0


def cmd_scan(args) -> int:
    policy = load_policy(args.policy)
    missing = _missing_paths(args.paths)
    if missing:
        for m in missing:
            log(f"error: no such file or directory: {m}")
        return 2
    bad = _non_regular_paths(args.paths)
    if bad:
        for b in bad:
            log(f"error: not a regular file: {b}")
        return 2
    # `--pdf` is a caller-named INPUT, like the positional paths: a typo must be
    # the documented input error (exit 2), not a high-severity row in an
    # otherwise successful scan (F69-20261126). Only the positional paths were
    # validated, so a mistyped render exited 0 and looked like a real finding.
    if args.pdf:
        pdf_path = Path(args.pdf)
        missing_pdf = _missing_paths([pdf_path])
        if missing_pdf:
            log(f"error: no such file or directory: {missing_pdf[0]}")
            return 2
        pdf_problem = _input_file_problem(pdf_path)
        if pdf_problem:
            log(f"error: cannot read {pdf_path}: {pdf_problem}")
            return 2
    info = scan_paths([Path(p) for p in args.paths], policy)
    if args.pdf:
        pdf = check_pdf(Path(args.pdf), policy)
        info["pdf"] = pdf
        info["rows"].extend(pdf["rows"])
        info["by_rule"] = dict(Counter(r["rule"] for r in info["rows"]))
        for sev in ("high", "medium", "low"):
            info[sev] = sum(1 for r in info["rows"] if r["severity"] == sev)
    out = {"policy": policy, **info}
    if args.json:
        # The report path may not resolve to a document the scan just read: the
        # atomic write_json would replace that input with JSON and exit 0.
        problem = _write_report(
            args.json, out,
            protected=[Path(f) for f in out.get("files") or []]
            + ([Path(args.pdf)] if args.pdf else [])
            # The policy file is a READ input of the same command; letting the
            # report overwrite it destroyed the scan's own configuration (F028).
            + ([Path(args.policy)] if getattr(args, "policy", None) else []),
            protected_dirs=[Path(p) for p in args.paths if Path(p).is_dir()])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    # `_missing_paths` refuses a path that does not exist; an EXISTING path that
    # yields no document is the same "read nothing, report clean" failure: an
    # empty directory (or one holding only figures/PDFs) printed "OOXML
    # formatting: clean" and exited 0, certifying a scan it never ran.
    checked = bool(out.get("files"))
    if checked:
        print(format_note(out))
    else:
        print("OOXML formatting: not checked -- no .docx under "
              + ", ".join(str(p) for p in args.paths))
    for r in out["rows"]:
        flag = " (field-protected)" if r.get("protected") else ""
        print(f"  [{r['severity']:6s}] {r['rule']:9s} {r['location']:>12s}  {r['evidence'][:100]}{flag}")
    if not checked:
        return 2
    return 1 if (args.strict and out["rows"]) else 0


def cmd_fix(args) -> int:
    policy = load_policy(args.policy)
    if getattr(args, "unlink_zotero_fields", False):
        # The explicit submission-copy opt-in (README's `--unlink-zotero-fields`):
        # the refresh runs first, then the fields are flattened to their correct
        # visible text. Refused (exit 1) when the refresh cannot make the
        # numbering clean -- flattening stale numbering freezes the wrong numbers.
        policy = dict(policy)
        policy["unlink_zotero_fields"] = True
    src, out = Path(args.file), Path(args.out)
    if src.resolve() == out.resolve():
        log("error: --out must differ from the input")
        return 2
    problem = _input_file_problem(src)
    if problem:
        log(f"error: cannot read {src}: {problem}")
        return 2
    # `--out` is a write destination exactly like `--json`: the fixer stages a
    # temp beside it and os.replace()s into it, so a symlinked parent redirects
    # the fixed manuscript outside the package (F43).
    problem = _output_path_problem(out, [src, args.policy])
    if problem:
        log(f"error: refusing to write --out: {problem}")
        return 2
    if args.json:
        # `--json` is the same kind of destination as `--out`: writing the
        # report over the input (or over the just-fixed output) destroys it
        # while the command exits 0. Refuse before doing any work.
        problem = _output_path_problem(Path(args.json), [src, out, args.policy])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    rep = fix_package(src, out, policy)
    if not rep.get("verified"):
        log(f"error: {rep.get('error') or 'the fix could not be verified'}")
        if args.json:
            problem = _write_report(args.json, rep,
                                    protected=[src, out, args.policy])
            if problem:
                log(f"error: could not write --json: {problem}")
                return 2
        return 1
    v = rep["verified"]
    # `ok: false` is a FAILURE (exit 1): the summary line must not read as a
    # success the exit code contradicts.
    head = "fixed" if rep["ok"] else "fix FAILED for"
    print(f"{head} {src.name} -> {out.name}: {len(rep['changes'])} change(s); "
          f"mechanical findings {v['mechanical_findings_before']} -> {v['mechanical_findings_after']}; "
          f"text identical={v['text_identical']}; parts intact={v['parts_intact']}; "
          f"schema={v['schema_detail']}")
    if not rep["ok"]:
        print(f"  the repaired file was NOT accepted: "
              f"{rep.get('error') or 'a verification check failed -- see the JSON report'}")
        # fix_package publishes OUT only after verification, so a rejected fix
        # leaves a pre-existing good file (if any) untouched. There is no
        # rejected artifact to remove here.
    for c in rep["changes"]:
        print(f"  - {c}")
    # Step 0's contract is that a refused Zotero refresh "is reported"; it was
    # only stored in the report's `zotero_refresh` sub-dict, so `fix` printed a
    # clean "fixed" summary and exited 0 while (for example) the citation fields
    # in word/header1.xml were never renumbered. Report it in the human summary
    # too, with the reason, so the success line is not read as a full refresh.
    _zr = rep.get("zotero_refresh") or {}
    _skip = str(_zr.get("skip") or "")
    if (_skip and not _zr.get("nothing_to_do") and not _zr.get("changed")
            and _skip != "no live citation fields"):
        print(f"  [gap] the local Zotero refresh was REFUSED, so this copy keeps the "
              f"authored numbering: {_skip}")
    if args.json:
        problem = _write_report(args.json, rep, protected=[src, out, args.policy])
        if problem:
            log(f"error: could not write --json: {problem}")
            return 2
    return 0 if rep["ok"] else 1


def cmd_check_pdf(args) -> int:
    policy = load_policy(args.policy)
    if args.json:
        problem = _output_path_problem(Path(args.json), [Path(args.pdf), args.policy])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    res = check_pdf(Path(args.pdf), policy)
    # `ok is None` is a skipped tool; `ok is False` with 0 pages is an
    # unreadable/missing PDF whose empty text parses as 0 pages and 0 blank
    # pages. Both must NOT print the clean summary (Rule 10: a skipped/failed
    # integrity check is reported as skipped). A readable PDF with blank pages
    # keeps its real summary below.
    if res["ok"] is None or (res["ok"] is False and not res["pages"]):
        row = (res.get("rows") or [{}])[0]
        detail = (row.get("detail") or row.get("evidence")
                  or "the PDF could not be checked")
        print(f"{args.pdf}: NOT CHECKED: {detail}")
    else:
        print(f"{args.pdf}: {res['pages']} page(s); blank pages: "
              f"{res['blank_pages'] or 'none'}")
    if args.json:
        problem = _write_report(args.json, res, protected=[Path(args.pdf), args.policy])
        if problem:
            log(f"error: could not write --json: {problem}")
            return 2
    return 0 if res["ok"] is True else 1


# Field-integrity faults that are Zotero's own shapes ("bad-citation-json", a
# Zotero field without its separate, a duplicate citationID, a stray Zotero
# instruction). `unclosed-field`/`duplicate-separate` can belong to ANY Word
# field, so they count only when their message names a Zotero field kind. A
# field END/SEPARATE with no matching BEGIN is a broken field STRUCTURE whatever
# its kind: Word cannot render it predictably, so both are hard faults too.
ZOTERO_FAULT_CODES = ("bad-citation-json", "no-separate", "duplicate-citation-id",
                      "zotero-instr-outside-field", "end-outside-field",
                      "separate-outside-field")
ZOTERO_FAULT_KIND_WORDS = ("the item field", "the bibliography field",
                           "the zotero-other field")


def zotero_structural_faults(report: dict) -> list:
    """The Zotero field-integrity errors of one `zotero_report_for_docx` report.

    A citation field whose instruction does not parse (or which has no
    separate, a duplicate citationID, an unclosed field) drops out of every
    FMT-Z rule, so the parity rows alone read "CLEAN" on a corrupt document.
    These are the faults `zotero-check` must report and fail on before an author
    flattens the fields.

    A multi-part inventory prefixes each message with its part
    ("word/footnotes.xml: [bad-citation-json] ..."), so the code is read after
    an optional part name: a document that carries footnotes.xml (every
    Word-produced file does) is otherwise declared clean again.
    """
    out = []
    for msg in report.get("errors") or []:
        # The part-name prefix can contain a space ("word/my notes.xml: ..."),
        # which `\S+:` could never span: the fault code read as "" and the row
        # was dropped, so `zotero-check` printed CLEAN (exit 0) on a broken
        # field -- the exact regression the multi-part prefix parse closed.
        m = re.match(r"(?:\S[^\n]*?: )?\[([a-z][a-z\-]*)\]", str(msg))
        code = m.group(1) if m else ""
        if code in ZOTERO_FAULT_CODES:
            out.append(str(msg))
        elif code in ("unclosed-field", "duplicate-separate") and \
                any(word in str(msg) for word in ZOTERO_FAULT_KIND_WORDS):
            out.append(str(msg))
    return out


def cmd_zotero_check(args) -> int:
    """`zotero-check`: what a Word/Zotero refresh would rewrite in this DOCX.

    Read-only and library-free: the citation fields embed their own itemData and
    the bibliography entries are ordinary paragraphs, so the check runs on any
    machine. Exit 1 when a high-severity row exists (FMT-Z1/Z2/Z4) -- i.e. the
    document's numbering is not the numbering a refresh produces -- or when a
    Zotero field itself is structurally broken (unparseable citation JSON, no
    separate, duplicate citationID, an unclosed field): such a field is absent
    from every numbering rule, so "no rows" would otherwise print CLEAN on a
    document whose citation cache cannot be trusted.
    """
    path = Path(args.file)
    if args.json:
        problem = _output_path_problem(Path(args.json), [path])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    # A FIFO named trap.docx wedged the check forever inside ZipFile(); a
    # symlink was followed instead of refused (F071).
    _inp = _input_file_problem(path)
    if _inp:
        error = f"unreadable DOCX ({_inp})"
        print(f"[FAIL] {path}: {error}")
        if args.json:
            _werr = _write_report(args.json, {"file": str(path), "rows": [],
                                              "style_ids": {}, "counts": {},
                                              "field_integrity_faults": [error],
                                              "ok": False, "error": error})
            if _werr:
                log(f"error: could not write --json: {_werr}")
                return 2
        return 1
    try:
        with zipfile.ZipFile(path) as pkg:
            names = list(pkg.namelist())
            if "word/document.xml" not in names:
                raise KeyError("word/document.xml")
            # EVERY part that can hold fields, not just the main one: a
            # note-style manuscript keeps its citations in word/footnotes.xml
            # (or endnotes/header/footer/comments), and reading only
            # document.xml printed CLEAN, exit 0 for a document whose
            # footnotes a Word/Zotero refresh would rewrite.
            part_names = [n for n in names
                          if n in ZOTERO_FIELD_PARTS or ZOTERO_FIELD_AUX_PARTS_RE.search(n)]
            # Untrusted input budget (per part and archive-wide) + entity
            # refusal: this reader used to decompress every field-carrying part
            # without a cap.
            problem = _docx_zip_problem(pkg)
            if problem:
                raise OSError(problem)
            parts = [(n, ooxml_part_text(_docx_xml_part_guarded(pkg, n)))
                     for n in part_names]
            # EVERY store the package-level scan reads, customXml payloads
            # included: the CLI printed "style store(s): ..." and CLEAN while a
            # third store in customXml/item<N>.xml was visible only to the
            # stage gate's scan.
            style_names = [n for n in ("word/settings.xml", "docProps/custom.xml")
                           if n in names]
            style_names += [n for n in names if re.match(r"customXml/item\d*\.xml$", n)]
            style_parts = {n: ooxml_part_text(_docx_xml_part_guarded(pkg, n))
                           for n in style_names}
            # A malformed part is UNREADABLE, not "no fields": the regex readers
            # below tolerate a truncated tag, so a DOCX Word cannot open printed
            # CLEAN with exit 0. Parse every field-carrying part before any
            # verdict (the same ET parse `scan` uses, which reports FMT-X1).
            for n, text in parts + sorted(style_parts.items()):
                ET.fromstring(text)
    except (OSError, zipfile.BadZipFile, KeyError, RuntimeError, NotImplementedError,
            ET.ParseError, zlib.error, EOFError) as e:
        error = f"unreadable DOCX ({type(e).__name__}: {e})"
        print(f"[FAIL] {path}: {error}")
        # `--json` is the recorded artifact: a consumer must be able to tell an
        # unreadable input from "the check did not run", so the failure is
        # written here too instead of returning before the report block below
        # (an old file at that path stayed stale). `cmd_zotero_refresh` writes
        # its own failure report the same way.
        if args.json:
            _werr = _write_report(args.json, {"file": str(path), "rows": [],
                                              "style_ids": {}, "counts": {},
                                              "field_integrity_faults": [error],
                                              "ok": False, "error": error})
            if _werr:
                log(f"error: could not write --json: {_werr}")
                return 2
        return 1
    xml = next(x for n, x in parts if n == "word/document.xml")
    paras = [text_of(p[2]) for p in paragraphs(xml)]
    styles = zotero_style_ids(style_parts)
    rows = zotero_parity_rows_for_parts(parts, styles)
    state = zotero_citation_state(xml, paras, styles)
    # ... over EVERY field-carrying part: the count beside the citation count
    # (itself package-wide) read only document.xml, so a note-style manuscript
    # printed "N citation(s); 0 distinct cited item(s)".
    distinct_items = len(zotero_package_order(parts))
    report = zotero_report_for_docx(path)
    faults = zotero_structural_faults(report)
    counts_report = report.get("counts") or state["report"]["counts"]
    counts = Counter(r["rule"] for r in rows)
    print(f"{path}")
    print(f"  live field(s): {counts_report.get('item', 0)} citation, "
          f"{counts_report.get('bibliography', 0)} bibliography; "
          f"{distinct_items} distinct cited item(s); "
          f"style store(s): {styles or 'none'}")
    if not rows and not faults:
        print("  CLEAN -- the markers, the bibliography order and the style store(s) agree; "
              "a Word/Zotero refresh reproduces this numbering")
    for fault in faults:
        print(f"  [field-integrity] {fault}")
    for r in rows:
        print(f"  [{r['rule']}] {r['severity']}: {r['evidence']}")
        print(f"      {r['detail']}")
    if faults:
        print(f"  {len(faults)} field-integrity fault(s): a field this broken is not "
              f"inventoried by the numbering rules; repair it in Word/Zotero and re-run "
              f"this check before flattening the fields")
    print(f"  {len(rows)} row(s): "
          + (", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"))
    if args.json:
        _werr = _write_report(args.json, {"file": str(path), "rows": rows,
                                          "style_ids": styles, "counts": dict(counts),
                                          "field_integrity_faults": faults})
        if _werr:
            log(f"error: could not write --json: {_werr}")
            return 2
    return 1 if faults or any(r["severity"] == "high" for r in rows) else 0


def cmd_zotero_refresh(args) -> int:
    """`zotero-refresh`: repair the stale numbering/bibliography offline.

    The repair runs only when every field resolves and the result passes the
    same FMT-Z checks `zotero-check` runs; otherwise nothing is written and the
    reason is printed (exit 1). The NOTHING-TO-DO cases exit 0: "no live citation
    fields" (a document that carries no field to refresh) and the CLEAN document
    whose markers/bibliography already are what a refresh would write (the
    report carries `nothing_to_do: true`). `--out` writes a copy; without it the
    file is replaced in place (the pipeline's own callers do the same on a temp
    copy).
    """
    policy = load_policy(args.policy)
    if args.out:
        problem = _output_path_problem(Path(args.out),
                                       [Path(args.file), args.policy])
        if problem:
            log(f"error: refusing to write --out: {problem}")
            return 2
    if args.json:
        problem = _output_path_problem(
            Path(args.json),
            [Path(args.file)] + ([Path(args.out)] if args.out else []) + [args.policy])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    if getattr(args, "unlink", False):
        # refresh → verify → unlink, as ONE fixer chain: the flatten is refused
        # whenever the refresh could not make the numbering clean.
        src = Path(args.file)
        dst = Path(args.out) if args.out else src
        tmp = dst.with_name(f".{dst.name}.zotunlink{os.getpid()}.{os.urandom(6).hex()}.tmp")
        upolicy = dict(policy)
        upolicy["unlink_zotero_fields"] = True
        rep = fix_package(src, tmp, upolicy)
        if not rep.get("ok"):
            with contextlib.suppress(OSError):
                tmp.unlink()
            print(f"  no change: {rep.get('error') or 'the fixer refused the chain'}")
            if args.json:
                problem = _write_report(args.json, rep,
                                        protected=[Path(args.file), args.policy])
                if problem:
                    log(f"error: could not write --json: {problem}")
                    return 2
            return 1
        try:
            os.replace(tmp, dst)
        except OSError as e:                                            # noqa: BLE001
            with contextlib.suppress(OSError):
                tmp.unlink()
            print(f"  could not write {dst}: {e}")
            return 1
        v = rep.get("verified") or {}
        print(f"  unlinked: Zotero fields {v.get('zotero_fields_before', {}).get('zotero', '?')}"
              f" -> {v.get('zotero_fields_after', {}).get('zotero', '?')}"
              f" in {dst}")
        for line in rep.get("changes") or []:
            print(f"  [refresh] {line}")
        if args.json:
            problem = _write_report(args.json, rep,
                                    protected=[Path(args.file), args.policy])
            if problem:
                log(f"error: could not write --json: {problem}")
                return 2
        return 0
    res = None
    try:
        res = refresh_zotero_package(Path(args.file), args.out, policy)
    except (OSError, zipfile.BadZipFile, ET.ParseError, RuntimeError,
            NotImplementedError, UnicodeDecodeError, ValueError, zlib.error,
            EOFError) as e:
        # `scan`/`fix` report the same unreadable package as FMT-X1 instead of a
        # traceback; the refresh CLI is a documented command and must do the same
        # (an unsupported compression method or a malformed part used to escape).
        print(f"  no change: unreadable DOCX ({type(e).__name__}: {e})")
        if args.json:
            problem = _write_report(
                args.json,
                {"source": str(Path(args.file)), "ok": False,
                 "error": f"unreadable DOCX ({type(e).__name__}: {e})",
                 "changes": []},
                protected=[Path(args.file), args.policy])
            if problem:
                log(f"error: could not write --json: {problem}")
                return 2
        return 1
    for line in res.get("changes") or []:
        print(f"  [refresh] {line}")
    zot = res.get("zotero") or {}
    if zot.get("fields_fixed"):
        print(f"  renumbered {zot['fields_fixed']} stale marker(s); "
              f"parity rows: {zot.get('rows_before')} -> {zot.get('rows_after')}")
    if not res.get("changed"):
        print(f"  no change: {res.get('skip') or 'nothing to repair'}")
    if args.json:
        problem = _write_report(args.json, res,
                                protected=[Path(args.file), args.policy])
        if problem:
            log(f"error: could not write --json: {problem}")
            return 2
    # The docstring's contract: the repair runs only when every field resolves and
    # the result passes the FMT-Z checks; otherwise the reason is printed and the
    # exit status is 1. `ok=True, changed=False` with a recorded skip reason IS
    # that refusal (an unresolvable field, a non-numeric style, a rebuild it
    # declined), and returning 0 here let a caller gating on the exit status read
    # a refused/stale refresh as success. The NOTHING-TO-DO skips stay 0: "no
    # live citation fields" (no field exists to refresh) and a document the
    # refresh found ALREADY clean (`nothing_to_do`) -- a document that needs no
    # repair is a success, not a refusal, and a session that read the exit
    # status as "refused" would file a hand-off for correct numbering.
    refused = (bool(res.get("skip")) and not res.get("nothing_to_do")
               and str(res.get("skip")) != "no live citation fields")
    if not res.get("ok") or refused:
        return 1
    return 0


def _pdf_read_problem(path: Path) -> str:
    """Why `_read_pdf_bounded` would return None, or "" when the file is readable.

    A missing, symlinked, oversized or permission-denied PDF is an INPUT error;
    it must not reach a caller as the same `None` an empty XFA form produces.
    """
    p = Path(path)
    try:
        if p.is_symlink():
            return "it is a symlink, not a package file"
        if not p.is_file():
            return "no such file"
        if p.stat().st_size > MAX_PDF_BYTES:
            return f"it is larger than the {MAX_PDF_BYTES}-byte reading budget"
        with p.open("rb") as f:
            # Any readable regular file is not a PDF; a garbage file used to
            # reach xfa-export as an EMPTY form (F095).
            if f.read(5) != b"%PDF-":
                return "it is not a PDF (missing the %PDF- header)"
    except OSError as e:
        return f"{type(e).__name__}: {e}"
    return ""


def cmd_xfa_export(args) -> int:
    """`xfa-export`: readable rendering of a filled XFA form PDF."""
    # `_read_pdf_bounded` returns None for a missing, symlinked, oversized or
    # unreadable file and for a readable one that simply carries no answers;
    # mapping both to "no XFA dataset answers found" told the operator the form
    # was empty when the path itself was wrong.
    problem = _pdf_read_problem(Path(args.file))
    if problem:
        print(f"error: cannot read {args.file}: {problem}", file=sys.stderr)
        return 2
    text = xfa_export_text(Path(args.file))
    if not text:
        print(f"{args.file}: no XFA dataset answers found (nothing to export)")
        return 1
    out = Path(args.out) if args.out else Path(args.file).with_suffix(".xfa-answers.txt")
    # `--out` equal to the input (or a symlink at --out) replaced the PDF /
    # followed the link: the export is a REPORT, never a rewrite of its input.
    problem = _output_path_problem(out, [Path(args.file)])
    if problem:
        print(f"error: refusing to write {out}: {problem}", file=sys.stderr)
        return 2
    try:
        # A direct write_text truncated the destination before writing and left
        # a partial export on failure; the atomic writer replaces, never follows.
        _atomic_write_text(out, text)
    except OSError as exc:
        print(f"error: could not write {out}: {exc}", file=sys.stderr)
        return 2
    print(f"{args.file}: answers rendered to {out}")
    return 0


def cmd_validate(args) -> int:
    missing = _missing_paths(args.paths)
    if missing:
        for m in missing:
            log(f"error: no such file or directory: {m}")
        return 2
    bad = _non_regular_paths(args.paths)
    if bad:
        for b in bad:
            log(f"error: not a regular file: {b}")
        return 2
    report = validate_paths([Path(p) for p in args.paths], Path(args.json) if args.json else None,
                            timeout=args.timeout)
    if report.get("json_error"):
        log(f"error: refusing to write --json: {report['json_error']}")
        return 2
    for r in report["results"]:
        mark = {True: "OK  ", False: "FAIL", None: "SKIP"}[r["ok"]]
        detail = r.get("detail") or ""
        if r["ok"] is False and r.get("errors"):
            detail = r["errors"][0]
        print(f"{mark} {r['kind']:4s} {r['file']}  {str(detail)[:140]}")
    if not report["files"]:
        # An existing path that yields no .docx/.tex validated NOTHING; "0
        # file(s), 0 failure(s)" read as a pass for a deliverable gate that is
        # supposed to prove a document compiles. Say what happened, exit 2.
        print(f"validation: not checked -- no .docx/.tex/.pdf under "
              + ", ".join(str(p) for p in args.paths))
        return 2
    if not report["ok"] and not report["failed"] and not report.get("passed"):
        print(f"validation: not checked -- {report['files']} file(s) were skipped "
              f"(fragment or no TeX engine); nothing was compiled or validated")
        return 2
    print(f"validation: {report['files']} file(s), {report['failed']} failure(s)"
          + ("" if report["ok"] else " -- fix and re-run"))
    return 0 if report["ok"] else 1


def cmd_lookup(args) -> int:
    """`lookup [--kind KIND] Q`: resolve a searchable placeholder.

    Verdicts: found / absent (a verified negative) / error (never fatal).  The
    positional form `lookup "<title>"` still means a preprint search.
    """
    queries = [q for q in ([args.query] if args.query else []) + list(args.q or []) if q]
    if not queries:
        print("ERROR: give at least one query (positional or --q)", file=sys.stderr)
        return 2
    if args.json:
        # The only --json handler that wrote without the shared guard: a
        # symlinked parent redirected the report outside the package (F27).
        problem = _output_path_problem(Path(args.json), [])
        if problem:
            log(f"error: refusing to write --json: {problem}")
            return 2
    results = [lookup_kind(args.kind, q, timeout=args.timeout) for q in queries]
    if args.json:
        _werr = _write_report(args.json, results)
        if _werr:
            log(f"error: could not write --json: {_werr}")
            return 2
    for res in results:
        print(f"[{res['kind']}] {res['query']!r} -> {res['verdict']} "
              f"({len(res['hits'])} hit(s))")
        for h in res["hits"]:
            print(f"  {h.get('source')}: {str(h.get('title'))[:90]} | "
                  f"{h.get('doi') or h.get('orcid') or h.get('sha') or ''} | "
                  f"{h.get('date') or ''}")
        for e in res["errors"]:
            print(f"  [warn] {e}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="report style/formatting findings")
    s.add_argument("paths", nargs="+")
    s.add_argument("--policy")
    s.add_argument("--json")
    s.add_argument("--pdf", help="also check a rendered PDF for blank pages")
    s.add_argument("--strict", action="store_true", help="exit 1 when any finding exists")
    s.set_defaults(func=cmd_scan)
    f = sub.add_parser("fix", help="write a fixed copy of one DOCX")
    f.add_argument("file")
    f.add_argument("--out", required=True)
    f.add_argument("--policy")
    f.add_argument("--unlink-zotero-fields", action="store_true",
                   help="also flatten the (refreshed) Zotero citations/bibliography to plain "
                        "text: the submission-copy policy. Refused when the offline refresh "
                        "cannot make the numbering clean first.")
    f.add_argument("--json")
    f.set_defaults(func=cmd_fix)
    p = sub.add_parser("check-pdf", help="blank-page check of a rendered PDF")
    p.add_argument("pdf")
    p.add_argument("--policy")
    p.add_argument("--json")
    p.set_defaults(func=cmd_check_pdf)
    z = sub.add_parser("zotero-check", help="what a Word/Zotero refresh would rewrite "
                                            "(stale markers, bibliography order, style stores)")
    z.add_argument("file")
    z.add_argument("--json")
    z.set_defaults(func=cmd_zotero_check)
    zr = sub.add_parser("zotero-refresh", help="repair stale Zotero numbering and the "
                                               "bibliography order offline (no Word/Zotero)")
    zr.add_argument("file")
    zr.add_argument("--out", help="output path (default: replace the file in place)")
    zr.add_argument("--policy")
    zr.add_argument("--unlink", action="store_true",
                    help="after the refresh, flatten the citation fields to plain text (the "
                         "submission copy; runs the full fixer chain so the ordering "
                         "refresh→verify→unlink is enforced)")
    zr.add_argument("--json")
    zr.set_defaults(func=cmd_zotero_refresh)
    xe = sub.add_parser("xfa-export", help="render a filled XFA form PDF's answers as "
                                           "readable text (the shell workaround)")
    xe.add_argument("file")
    xe.add_argument("--out")
    xe.set_defaults(func=cmd_xfa_export)
    v = sub.add_parser("validate", help="validate DOCX XML/schema and compile .tex files")
    v.add_argument("paths", nargs="+")
    v.add_argument("--json")
    v.add_argument("--timeout", type=int, default=300)
    v.set_defaults(func=cmd_validate)
    lk = sub.add_parser("lookup", help="resolve a searchable placeholder (preprint / DOI / "
                                       "accession / repository / archive / ORCID)")
    lk.add_argument("query", nargs="?", help="the query (default kind: preprint)")
    lk.add_argument("--q", action="append",
                    help="another query (repeatable; batch a whole placeholder list)")
    lk.add_argument("--kind", default="preprint",
                    choices=["preprint", "paper", "title", "doi", "accession", "repository",
                             "repo", "commit", "archive", "deposit", "orcid", "gene"])
    lk.add_argument("--json")
    lk.add_argument("--timeout", type=int, default=30)
    lk.set_defaults(func=cmd_lookup)
    sf = sub.add_parser("scan-figures", help="OCR submitted figure rasters and compare "
                                              "their labels with the manuscript's vocabulary")
    sf.add_argument("paths", nargs="+")
    sf.add_argument("--terms", help="extra expected terms, comma/semicolon separated")
    sf.add_argument("--from-docx", action="append", help="derive expected terms from this "
                                                         "manuscript DOCX (repeatable)")
    sf.add_argument("--json")
    sf.add_argument("--strict", action="store_true")
    sf.set_defaults(func=cmd_scan_figures)
    rl = sub.add_parser("repair-layout", help="repair table grid/identifier wrapping and "
                                              "duplicate PAGE fields, then verify")
    rl.add_argument("file")
    rl.add_argument("--out", required=True)
    rl.add_argument("--policy")
    rl.add_argument("--json")
    rl.set_defaults(func=cmd_repair_layout)
    args = ap.parse_args(argv)
    return args.func(args)
