#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""OOXML style/formatting audit and safe normalizer for submission packages.

The review/revise pipeline reads DOCX text only (the corpus converters keep
`w:t`/`w:instrText`), so layout and character formatting are invisible to it:
a break-only paragraph produced a blank page after the title page, journal
italics live half in a Zotero bibliography field and half in the body, the same
GitHub URL is hyperlinked in one section and plain text in another, quotes are
mixed straight/curly, and figure legends were hand-formatted with per-figure
spacing. This tool makes those defects checkable and fixes the mechanical ones.

    python3 paper_docx_format.py scan  PACKAGE_DIR [--pdf FILE.pdf] [--json OUT.json]
    python3 paper_docx_format.py fix   FILE.docx --out FILE.fixed.docx [--json OUT.json]
    python3 paper_docx_format.py check-pdf FILE.pdf
    python3 paper_docx_format.py zotero-check   FILE.docx      # what a refresh would rewrite
    python3 paper_docx_format.py zotero-refresh FILE.docx      # repair it offline (in place)
    python3 paper_docx_format.py scan-figures   FIGURES/ [--from-docx MS.docx]
    python3 paper_docx_format.py repair-layout  FILE.docx --out FILE.fixed.docx
    python3 paper_docx_format.py xfa-export     FORM.pdf       # readable rendering of the answers
    python3 paper_docx_format.py validate       PATH [...]     # DOCX XML/schema + .tex compile
    python3 paper_docx_format.py lookup         QUERY [...]    # resolve preprint/DOI/accession/...
    # policy overrides:  --policy policy.json  (see POLICY_DEFAULTS)

Design rules, each one the result of an observed failure:

* the OOXML readers are mostly regex/literal-prefix token walks over the part
  text (`paragraphs()`/`text_of()`/`run_is_italic()`); a few checks use
  ElementTree only to inspect a specific part. WRITING never re-serializes the
  XML. Re-serializing
  `word/document.xml` drops namespace declarations that `mc:Ignorable` still
  references and Word then refuses the file ("the file appears to be
  corrupted"). Every edit is a byte-level splice of the original text, so all
  untouched bytes stay untouched.
* every edit is collected against one parse of the current XML and applied from
  the END of the document backwards, so earlier offsets stay valid.
* `fix` verifies itself: `w:t` text is unchanged except for (a) punctuation
  normalization the policy asks for and (b) the recorded mechanical hygiene
  edits (stray-space/doubled-word cleanup, FMT-P4/FMT-G1), which the verifier
  accepts through `text_diff_only_recorded_edits`; the parts stay byte-identical,
  the package still parses (plus `docx validate` when that CLI is installed),
  and a re-scan shows every mechanical finding gone. The LIVE-FIELD FENCE additionally requires
  every Zotero field signature (kind, citationID, instruction, begin/separate/
  end balance) to come through the repair unchanged -- a fix that would add,
  remove or unbalance a field fails its own verification and the original file
  is kept -- unless the policy explicitly asks to unlink fields for a
  submission copy. Anything the fixer cannot repair is reported with
  `fix=style-field|policy|editorial|manual` instead of being "fixed" by
  guesswork.
* a finding inside a Zotero field (`w:fldChar begin ... end` + `ADDIN ZOTERO_*`
  instruction) is a field RESULT: Word cannot restyle it persistently because a
  refresh regenerates it. Such rows carry `protected=true`; the fix is the CSL
  style, or `unlink_zotero_fields: true` in the policy for a submission copy.

The module also carries the text-side ledgers the pipeline seeds for its
sessions (`number_ledger`, `key_term_rows`, `identifier_rows`,
`concept_family_rows`, `outline_rows`, `placeholder_ledger`). One of them is
two-sided on purpose: `claim_strength_rows` (check id J3) enumerates the `under`
(hedge) AND `over` (maximal claim) directions of every claim-bearing paragraph,
so a review cannot report the loud direction and leave the quiet one unexamined.

The scan also applies the VENUE's own display-item rules when the policy
declares them: `policy["tables"]` / `policy["figures"]` state where those items
belong and which side carries their caption (a venue profile's rules, rendered
into `format_policy.json` by the pipeline), and the scan reports
`FMT-TB1..FMT-TB3` for a table and `FMT-FG1..FMT-FG3` for a figure -- no
caption / caption on the wrong side / item before its area -- with
`policy[...].special` naming the items the venue itself treats differently
(a key-resources table inside the methods, a graphical abstract). A policy that
declares no rule for a kind reports nothing for it.

A display item's caption is ONE paragraph with ONE spacing and ONE style, and
the scan and the fixer read the same CAPTION BLOCK definition (a figure/table
label -- `Fig. 2 |`, `Figure S1.`, `Table 3 ...` -- plus the paragraphs that
continue it, inside the venue's own figures/tables area): `FMT-T2a`/`FMT-T2b`
check every paragraph of the block (a continuation left without direct spacing
renders one caption at two line spacings), `FMT-T2c` reports a caption split
across paragraphs and the fixer MERGES it into the label paragraph (runs
verbatim, the verifier told the join via `verified.caption_joins`; a block
carrying a drawing, a text box, a tracked change or a section break is left for
the revision arms), `FMT-T2d` aligns a caption carrying a paragraph style its
sibling captions in the same area do not, and `FMT-T2e` reports a caption body
that carries its bold label's weight while sibling captions keep a roman body.
The baseline-aware stage repair restores the base caption's per-character bold
pattern (keeping bold panel labels and live fields) when the candidate's body
is effectively all bold. The same base alignment is applied generally by
`restore_paragraph_run_formatting`: an aggressive rewrite-stage pass restores
every direct-rPr difference from the base (italic/bold/font/size/superscript/
character style per character, with live fields untouched) and reports any
paragraph that lost structural children (hyperlinks, drawings, bookmarks,
fields, tabs/breaks, paragraph properties); the conservative mode used by
other stages repairs only the mixed-to-uniform first-run spread.

The text-level rules include the "lone division" pair: a narrative paragraph
built from ONE sentence is `FMT-T9k` and a section holding exactly ONE
subsection is `FMT-T10f` -- the same shape rule at two levels of the outline
(a container that divides at all divides into more than one part), both
finding-tier, with end-matter statements, acronym lists, captions and table
cells exempt by construction.

The same policy carries the VENUE TEMPLATE's own blank-line slots
(`policy["empty_paragraph_slots"]`, derived from the journal's official Word
template by the pipeline): an empty paragraph whose (own, previous, next) style
signature is one of them is template chrome (a spacer before the title, a
placeholder between two headings) and is never reported or deleted. Stray empty
paragraphs that are NOT prescribed -- a lone blank line between a section head
and its first subsection, a run longer than `max_empty_paragraph_run` -- are
`FMT-S8`/`FMT-S6` and the fixer deletes them. The text-hygiene family catches
what a text-only corpus cannot see: a space that renders at the start or end of
a visual line (the correspondence e-mail one space to the right, a dangling
trailing space) is `FMT-P4` and mechanical; doubled spaces, bracket spacing and
zero-width marks are `FMT-P3`; a doubled word is `FMT-G1`; a possible lowercase
sentence start is `FMT-G2`; a missing space after punctuation is `FMT-G3`. The
style-convention family (`FMT-T10a`..`FMT-T10k`) reports mixed direct fonts,
spacing/indent/alignment drift inside one style, and heading numbering/level
anomalies for the editing arms. The formatting-island family makes accidental
character/word/sentence/paragraph emphasis visible to the guided review:
`FMT-T10g` is a boundary inside a word or a punctuation/symbol-only formatted
span (finding-tier), `FMT-T10h` is any other direct-formatting island (bold,
italic, underline, strike, caps, colour, highlight, font or size; advisory),
`FMT-T10i` is a whole paragraph whose base character formatting drifts from its
style siblings, `FMT-T10j` is a direct line-spacing/indent/alignment VALUE that
differs among style or caption siblings, and `FMT-T10k` is a whole-paragraph
font family/size contradicting the paragraph style (all advisory). Embedded images are checked against their own pixels: a figure
rescaled without its aspect ratio is `FMT-IM1` and the fixer restores the ratio
in `wp:extent`/`a:ext` (and the VML size). `policy
["cover_letter"]` carries the venue MANUSCRIPT template's front-matter style
ids and its header/footer part hashes plus the venue's cover-letter template
when one ships: a cover letter that uses those styles or carries those parts
while the venue ships no cover-letter template is `FMT-CL1` -- a letter
formatted as a manuscript, cleared only by the journal's own template/guideline
text quoted that REQUIRES the formatting.
"""

from __future__ import annotations

import sys as _sys
from pathlib import Path as _Path

_PARTS_DIRNAME = "paper_docx_format_parts"
# Every ordered part is required and an unlisted pNN_*.py is refused: the
# pipeline's loader has the same all-or-nothing preflight. Without it a bundle
# missing p03 loaded and then died at `main` with `NameError`, and a stray part
# would execute arbitrary code before any completeness check.
REQUIRED_PARTS = (
    "p00_core.py",
    "p01_text_rules.py",
    "p02_layout_edit.py",
    "p03_report_cli.py",
)


def _parts_dir() -> _Path:
    """The ordered implementation parts that live beside this loader."""
    return _Path(__file__).resolve().with_name(_PARTS_DIRNAME)


def _load_parts() -> None:
    """Execute every part, in order, in THIS module's globals."""
    parts = _parts_dir()
    if not parts.is_dir():
        raise SystemExit(
            f"{_Path(__file__).name}: missing {_PARTS_DIRNAME}/ beside this loader. "
            "A pipeline root must freeze the parts directory together with the "
            "loader (setup/sync-code copy the whole bundle).")
    files = sorted(parts.glob("p[0-9][0-9]_*.py"))
    if not files:
        raise SystemExit(f"{_PARTS_DIRNAME}/ carries no implementation parts")
    found = {p.name for p in files}
    missing = [name for name in REQUIRED_PARTS if name not in found]
    unexpected = sorted(found - set(REQUIRED_PARTS))
    if missing:
        raise SystemExit(
            f"{_Path(__file__).name}: the running tree is missing "
            f"{', '.join(_PARTS_DIRNAME + '/' + name for name in missing)} beside "
            f"{_Path(__file__).name}; refusing to start a bundle whose formatter "
            "cannot run.")
    if unexpected:
        raise SystemExit(
            f"{_Path(__file__).name}: the running tree carries unlisted "
            f"formatter part(s) in {_PARTS_DIRNAME}/: {', '.join(unexpected)}; "
            "refusing to execute code the bundle manifest does not name.")
    for part in files:
        code = compile(part.read_text(encoding="utf-8"), str(part), "exec")
        exec(code, globals(), globals())


_load_parts()



if __name__ == "__main__":
    _sys.exit(main())
