# -*- coding: utf-8 -*-
# Part 07/27 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# =====================================================================
# STAGE-QUALITY CHECKS: the language pass, the integration ledger and the
# "did the fix introduce a NEW class of defect" comparison.
# =====================================================================

SCAN_REGRESSION_IGNORE = ("FMT-T9h",)      # a separator convention, advisory by design
# The reporter's own advice per rule: the generic prose advice ("shorten the
# sentence") is wrong for a layout rule and sent a real stage looking in the
# wrong place. The repair command is named where one exists.
RULE_REPAIR_ADVICE = {
    "FMT-TB4": "make w:tblGrid agree with the cells' w:tcW "
               "(`paper_docx_format.py repair-layout`)",
    "FMT-TB5": "widen the column or shorten the identifier "
               "(`paper_docx_format.py repair-layout`)",
    "FMT-S10": "keep exactly one PAGE field in the referenced footer part",
    "FMT-IM4": "re-export the image at the venue's effective resolution",
    "FMT-IM5": "regenerate the artwork with the manuscript's spelling",
    "FMT-AV3": "name a locator the submission carries, or say 'available from the authors'",
}

# The `writing` tier's rubric: twelve named checks so a prose judgement cites
# something a second reader can re-check, instead of taste. Kept free of any
# provenance vocabulary (see test_judge_blinding.py): it says nothing about how
# either package was produced.
WRITING_RUBRIC = """WRITING RUBRIC — use it to justify every `writing`-tier row (one named check per row):
  Q1  the sentence's claim does not match the evidence: its premise is contradicted by the data
      or by another sentence, it claims MORE than the evidence supports (an overclaim) or it
      claims LESS than the evidence supports (an underclaim -- a supported result hedged into
      "may"/"could"/"suggests"/"a trend"/"preliminary"). Both directions are Q1; a hedge the
      evidence genuinely requires is correct and is not a row. A claim whose strength is wrong
      in the UNDER direction is a `correctness`-tier defect exactly like an overclaim (see J3)
  Q2  a formal-logic slip (converse/inverse swapped; "A therefore B" where only B-with-A holds)
  Q3  a logic jump (the conclusion needs a step the text never states)
  Q4  coherence (referents, connectors, tense: between sentences and inside one sentence; and the
      LINKAGE of each unit to its parent and to its next sibling -- a unit that does not follow
      from what precedes it, or that is not connected to the next one, is a row here or at Q12).
      The first sentence of a paragraph must connect to the PREVIOUS paragraph (a pronoun,
      connector, repeated term or stated relation): a paragraph opening with a bare new-topic
      assertion -- a named tool or entity dropped in with no link -- is a row; add the link,
      never delete the content
  Q5  an unexplained prerequisite (a term a reader would have to look up; define it once, in
      place). A LaTeX command or macro argument is NOT a prerequisite -- the full paper defines
      it, so never file a row for the argument of a macro
  Q6  redundancy (the same fact stated twice in one paragraph; a sentence whose content adds
      nothing to the one before it)
  Q7  non-academic wording (metaphor, hype, promotional adjectives, or a word, verb or connector
      that is less precise, less idiomatic or less established than the alternative the register
      itself uses). Judge this GENERICALLY and directionally: compare the two versions' readings
      of the same content and name which one is worse and by what -- academic vs conversational,
      precise vs vague, the established collocation vs an ad-hoc pairing. Never work from a fixed
      word list
  Q8  non-written register (spoken, short or colloquial forms where the formal equivalent exists)
  Q9  stiff, formulaic or translated phrasing and word order, and any sentence the reader must
      RE-READ to follow (stacked clauses, a referent that resolves only later, two ideas in one
      breath): the meaning survives, the idiom and the flow do not. Includes a literal rendering
      of another language's construction; split or reorder the sentence, never change its claim
  Q10 grammar (agreement, voice, dangling modifiers, parallelism)
  Q11 typography and punctuation (typos; a comma splice; a missing or wrong mark; a spaced hyphen
      used as a dash; mixed quotation marks; hundreds separators used inconsistently; a quantity
      whose unit typography hides its value). MECHANICAL SEPARATOR CONVENTIONS ARE NOT THIS ITEM:
      character spacing, blank lines and line or paragraph breaks belong to the format checks
      (M20) and the orchestrator's normalizer -- never a row here, and never scored twice
  Q12 segmentation and structure (one sentence carrying two ideas; one paragraph carrying two
      messages; an enumeration buried inside prose; a section whose subsections do not each carry
      an independent sub-topic, or a unit whose topic does not match its parent)
  HOW TO COMPARE TWO READINGS -- this is what makes small differences scorable: a difference is a
  row when ONE side is WORSE on a named item above, never merely because the two readings differ.
  Run the items over both versions of the same content, name the item, the register the worse side
  belongs to and the intended reading. ONE worse word, verb or connector is a MINOR row exactly
  like one typo, and "it appears only once" is not an exemption; a slip that recurs through a
  paragraph, or one that leaves a whole scope's topic unclear (Q12), is MAJOR. A difference where
  BOTH readings satisfy every item is cosmetic (0) for everyone -- "different" is not "worse".
  A row names its rubric item (`Q7` -- the row's `check` cell carries the FROZEN check id this
  rubric belongs to, `J3`: the Q1-Q12 items are the twelve faces OF J3, not check ids of their
  own, and a ledger row's `check` cell is always one of M1-M24/J1-J4), quotes the offending words
  and says what the sentence should read as. The tier carries the same four severity rungs as every
  other class: one slip is a MINOR row, prose a reader must work around is MAJOR, prose nobody can
  follow is CRITICAL/FATAL -- but every row counts, and ten unfixed rows are ten rows.
  Q1-Q11 correspond one-to-one to the eleven checks of the language pass every
  package-producing session runs from the same list
  (premise, logic slip, logic jump, coherence, unexplained prerequisite, redundancy, non-academic
  wording, register, stiff phrasing, grammar, typography); Q12 is the segmentation check, and a
  difference that cannot be named in this rubric is cosmetic for you as well.
  REFILE RULE: a row whose evidence shows the MEANING changed is not a `writing` row, whichever
  item it matches -- a premise the data contradict, a logic slip that changes what the claim
  asserts, a conclusion whose missing step leaves it unsupported, or a claim stronger/weaker than
  its evidence belongs to the `correctness` tier (the class rule above), where that tier's rows
  count first; this rubric justifies only rows whose meaning survives the fix."""

def language_pass_report(pkg: Path) -> dict:
    """The L1–L11 language-pass artifact of one package: coverage per step."""
    want = [f"L{i}" for i in range(1, 12)]
    path = pkg / "work" / "R6_language.md"
    if not path.is_file():
        return {"file": str(path), "present": False, "rows": 0, "steps_seen": [],
                "missing": want}
    rows = parse_markdown_table(path)
    # The coverage table is a SEPARATE table (step | rows changed | note); a bare
    # `L1` line, or a change-log row that cites L1, is not a coverage row. Parse
    # the coverage table by its own header and require a numeric change count and
    # a note, so eleven bare labels no longer satisfy the gate.
    coverage_rows = []
    for block in parse_markdown_blocks(path):
        header = [str(h).strip().lower() for h in (block.get("header") or [])]
        if ("step" in header and any("row" in h for h in header)
                and any("note" in h for h in header)):
            coverage_rows.extend(block.get("rows") or [])
    steps = set()
    for row in coverage_rows:
        m = re.fullmatch(r"L(\d{1,2})", str(row.get("step") or "").strip())
        if not m:
            continue
        changed = next((str(row.get(k) or "").strip() for k in row if "row" in k), "")
        note = next((str(row.get(k) or "").strip() for k in row if "note" in k), "")
        if re.fullmatch(r"\d+", changed) and note:
            # Normalise the digits: a naturally zero-padded `L01` is the same
            # step as `L1`, and the comparison below is exact (F130).
            steps.add(f"L{int(m.group(1))}")
    seen = sorted(steps, key=lambda s: int(s[1:]))
    return {"file": str(path), "present": True, "rows": len(rows), "steps_seen": seen,
            "missing": [s for s in want if s not in steps]}


def check_language_pass(ctx: Ctx, rec: dict, pkg: Path, label: str,
                        errs: list, warns: list) -> dict:
    """Record (and, under --strict-artifacts, fail) the language-pass coverage."""
    rep = language_pass_report(pkg)
    rec["language_pass"] = {"present": rep["present"], "rows": rep["rows"],
                            "steps_seen": rep["steps_seen"], "missing": rep["missing"]}
    if not rep["present"]:
        msg = (f"{label}: no work/R6_language.md -- the L1-L11 language pass is a required "
               f"artifact of every package-producing stage: one row per change plus one coverage "
               f"row per step (including the steps that changed nothing)")
        (errs if strict_dispositions(ctx) else warns).append(msg)
    elif rep["missing"]:
        msg = (f"{label}: the language pass covers {11 - len(rep['missing'])}/11 steps; no "
               f"coverage row for {', '.join(rep['missing'])} (a step with no row is an "
               f"unaudited step)")
        (errs if strict_dispositions(ctx) else warns).append(msg)
    return rec["language_pass"]


def scan_regression_problems(ctx: Ctx, before_sources: list, after_sources: list,
                             label: str, fixer_reclassified=None,
                             policy: dict = None) -> tuple:
    """(errors, warnings): did the OUTPUT introduce a new finding-tier family?

    Every package-producing stage is compared with the package it started from,
    per rule, over the finding-tier families only.  A family the input did not
    have AT ALL and the output now has is a failure ("the fix introduced a new
    class of defect": a new mega-paragraph, a new nested parenthesis, a new
    value+unit outside siunitx, a new long abstract sentence).  Growth inside a
    family that was already present is reported as a warning, because a stage
    legitimately trades rows inside a family (splitting one sentence can create
    a shorter one elsewhere).

    `fixer_reclassified` names the rules the orchestrator's OWN format fixer
    gained rows for in the delivered package while merging split captions (see
    `_scan_rule_delta` + `add_stage_quality_checks`): a family that appeared
    because the caption text is now READ as a legend is a pipeline-side
    text-model artifact, reported as a warning -- the review still disposes the
    rows -- instead of failing a stage that changed no text.

    This is ALSO where the venue's own TABLE rule is enforced (rules FMT-TB1
    ..FMT-TB3): a rule the venue profile declares is not a regression question
    -- a delivered package may not carry a table whose caption or placement
    breaks the venue's own declaration, whether or not the package it started
    from did. The check is skipped (nothing is invented) when the profile
    declares no table rule.
    """
    mod = _format_module()
    if mod is None:
        # An unavailable OOXML engine is a COVERAGE GAP, not a clean comparison:
        # returning ([], []) let a stage pass with every formatting rule
        # unexamined. The manifest fence refuses a root with a missing/tampered
        # frozen module; this covers a scanner that cannot load for any other
        # reason (a syntax error, a stripped copy) and every caller -- including
        # `--format-gate`, which otherwise sees no rows and certifies.
        return ([f"{label}: the OOXML formatting scanner ({DOCX_FORMAT_MODULE}) is "
                 f"UNAVAILABLE next to the driver, so no formatting rule was examined; "
                 f"restore the module (or run from a root whose bundle is complete) "
                 f"and re-check"], [])
    # `policy` may be supplied by a caller with no Ctx (the sandbox self-check
    # reads the sandbox's own format_policy.json): the pre-flight must reach the
    # same verdict as the postcheck it previews.
    policy = policy or (format_policy_of(ctx) if ctx is not None else None)
    before_info = scan_format_in_sources(before_sources, policy=policy)
    after_info = scan_format_in_sources(after_sources, policy=policy)

    def counts(info) -> Counter:
        c = Counter()
        for r in info.get("rows") or []:
            rule = str(r.get("rule") or "")
            if rule in SCAN_REGRESSION_IGNORE:
                continue
            tier = r.get("tier") or (mod.tier_of(rule) if hasattr(mod, "tier_of") else "advisory")
            if tier == "finding":
                c[rule] += 1
        return c

    before, after = counts(before_info), counts(after_info)
    errs, warns = [], []
    fixer_reclassified = set(fixer_reclassified or ())
    for rule in sorted(set(before) | set(after)):
        if rule in DISPLAY_RULE_IDS:
            # The venue's table/figure rule is enforced by `display_rule_errors`
            # below, with the item named and the right fix; the generic "shorten
            # the sentence / use siunitx" advice would be wrong for it.
            continue
        if after[rule] <= before[rule]:
            continue
        if before[rule] == 0:
            if rule in fixer_reclassified:
                warns.append(
                    f"{label}: the new {rule} row(s) ({after[rule]}) come from the "
                    f"orchestrator's own format normalization (it merged split captions, "
                    f"which changes how the caption's text is read), not from this stage's "
                    f"edit -- recorded in the run's FORMAT_FIX artifact; the review disposes "
                    f"the row(s)")
                continue
            sample = [r for r in (after_info.get("rows") or [])
                      if str(r.get("rule") or "") == rule][:3]
            where = "; ".join(
                f"{r.get('document') or '?'}"
                + (f" / {r.get('location')}" if r.get("location") else "")
                + (f" ({str(r.get('evidence') or '')[:70]})" if r.get("evidence") else "")
                for r in sample)
            advice = RULE_REPAIR_ADVICE.get(
                rule, "shorten the sentence, split the paragraph, unwrap the parentheses, "
                      "use siunitx")
            errs.append(
                f"{label}: the delivered package introduces a NEW finding-tier defect family "
                f"{rule} ({after[rule]} row(s); the package it started from had none) -- fix it "
                f"({advice}) or record why the ruler itself is wrong"
                + (f" -- first row(s): {where}" if where else ""))
        else:
            warns.append(f"{label}: {rule} rows grew {before[rule]} -> {after[rule]} between the "
                         f"input and the delivered package")
    errs.extend(display_rule_errors(after_info, label))
    return errs, warns


# The code-side rule ids of the venue's DISPLAY rules (paper_docx_format): the
# rows a profile-declared table/figure rule produces, and the only rows the
# pipeline gates a delivered package on through this module.
DISPLAY_RULE_IDS = ("FMT-TB1", "FMT-TB2", "FMT-TB3",
                    "FMT-FG1", "FMT-FG2", "FMT-FG3")


def display_rule_errors(info: dict, label: str) -> list:
    """The venue's declared DISPLAY rules, enforced on one scan's output (pure).

    One error per FMT-TB*/FMT-FG* row the scan of the DELIVERED package found:
    the profile declared the rule, so the package may not carry it. A profile
    that declares no rule for a kind produces no rows for it, so nothing is
    invented and nothing is gated.
    """
    errs = []
    for r in info.get("rows") or []:
        rule = str(r.get("rule") or "")
        if rule not in DISPLAY_RULE_IDS:
            continue
        noun = "table" if rule.startswith("FMT-TB") else "figure"
        errs.append(
            f"{label}: the venue's own {noun} rule is not met -- {rule} "
            f"({r.get('document')}: {r.get('location')}; {r.get('evidence')}). "
            f"{str(r.get('detail') or '').strip()}")
    return errs


# The columns that MAKE a table the integration ledger (rather than the session's
# own orientation/summary table, which is welcome documentation but carries none
# of the per-difference fields the postcheck has to read).
INTEGRATION_LEDGER_COLUMNS = ("donor", "artifact", "size", "finding effect", "verdict",
                              "revalidated")

# The DIFF_LEDGER prompt's fixed vocabularies (F65). `verdict` classifies a
# difference as an edit (port/synthesize) or a deliberate non-edit; a token
# outside this set is unclassified, so the Rule 1B port gate cannot see it.
INTEGRATION_LEDGER_VERDICTS = ("port", "keep-self", "synthesize", "ignore-cosmetic")
# A legacy NON-EDIT spelling an already-shipped integration fixture uses
# (`drop`). It names the same disposition as keep-self -- do not adopt the donor
# item -- so it is not an unclassified row; it is NOT part of the documented
# vocabulary above (the prompt still asks for keep-self).
INTEGRATION_LEDGER_LEGACY_VERDICTS = ("drop",)
INTEGRATION_LEDGER_SIZES = ("small", "large")


def _ledger_header_key(cell) -> str:
    """A ledger header without its prompt's parenthetical explanation."""
    text = str(cell or "").strip().lower()
    text = re.sub(r"\s*\(.*\)\s*$", "", text).strip()
    return text


def _ledger_block_rows(block: dict) -> list:
    """Rows of one block keyed by normalized ledger header."""
    head = list(block.get("header") or [])
    keys = [_ledger_header_key(c) for c in head]
    return [{key: row.get(raw, "") for raw, key in zip(head, keys)}
            for row in block.get("rows") or []]


def integration_ledger_rows(path: Path) -> list:
    """The LEDGER rows of DIFF_LEDGER.md, not the session's other tables.

    A ledger file legitimately carries more than one table -- an orientation or
    "state of the package" summary first, the ledger below it. parse_markdown_table()
    reads the FIRST table's header (and every block that repeats it), so a session
    that opened the file with `| version | payload files | ... |` had that four-row
    summary parsed AS the ledger and failed with "4 ledger row(s) carry no
    `artifact`" although the ledger itself was complete and correct (r1_i3,
    2026-09-22 -- that failure cost the whole repair session). Pick the table that
    carries the ledger's own columns; fall back to the first table when the file
    has no such table, so a truly column-less ledger still reports what it lacked.
    """
    blocks = parse_markdown_blocks(path)
    if not blocks:
        return []
    def score(block) -> int:
        head = [_ledger_header_key(c) for c in (block.get("header") or [])]
        return sum(1 for c in INTEGRATION_LEDGER_COLUMNS if c in head)
    best = max(range(len(blocks)), key=lambda i: score(blocks[i]))
    if score(blocks[best]) >= 2:
        head = blocks[best]["header"]
        return [row for b in blocks if b["header"] == head
                for row in _ledger_block_rows(b)]
    head = blocks[0]["header"]
    return [row for b in blocks if b["header"] == head
            for row in _ledger_block_rows(b)]


def _ledger_verdict_token(verdict_key: str, vocabulary=INTEGRATION_LEDGER_VERDICTS) -> str:
    """The documented token a normalized `verdict` cell starts with ('' if none)."""
    return next((tok for tok in vocabulary
                 if re.match(r"^" + re.escape(tok) + r"\b", verdict_key)), "")


def integration_ledger_report(out: Path, donors: list, expect_both_levels: bool) -> dict:
    """Parse integrated/DIFF_LEDGER.md: size classes, artifacts, finding effects,
    and the Rule 1B re-verification verdict."""
    rows = integration_ledger_rows(out / "DIFF_LEDGER.md")
    sizes, missing_artifact, missing_finding, undoes, seen_donors = Counter(), [], [], [], set()
    missing_revalidated, invalid_ports, invalid_revalidated = [], [], []
    missing_verdict, invalid_verdict, invalid_size = [], [], []
    edit_rows = 0
    # The presence test and the value reader must use ONE vocabulary: the value
    # is read from `revalidated` OR the prompt's `re_validation` spelling, so a
    # compliant `re_validation` header is not misread as a legacy table (F126).
    has_revalidated_column = any("revalidated" in r or "re_validation" in r for r in rows)
    has_verdict_column = any("verdict" in r for r in rows)
    for r in rows:
        size = " ".join(str(r.get("size") or "").split()).strip().lower()
        sizes[size] += 1
        donor = str(r.get("donor") or "").strip()
        if donor:
            seen_donors.add(donor)
        # F65: the prompt FIXES the two vocabularies (`verdict (port / keep-self
        # / synthesize / ignore-cosmetic)`, `size (small / large)`). The reader
        # only tested "starts with port/synth" and counted any size token, so
        # `delete`/`maybe` passed as a non-edit (bypassing the port gate) and
        # `huge` collapsed the size-class requirement. A cell that starts with a
        # documented token is that token (the prompt shows `port (from w2)`);
        # anything else is unclassified and reported, never silently kept.
        if size and not any(re.match(r"^" + re.escape(tok) + r"\b", size)
                            for tok in INTEGRATION_LEDGER_SIZES):
            invalid_size.append(f"{donor or '?'}: size={size}")
        if not str(r.get("artifact") or "").strip():
            missing_artifact.append(donor or "?")
        fe_raw = str(r.get("finding effect") or r.get("finding_effect") or "").strip()
        fe = fe_raw.lower()
        if not fe:
            missing_finding.append(donor or "?")
        elif fe.startswith("undo"):
            # Keep the id's own case in the message ("undoes F-002"): the
            # warning goes to a human and to the change log.
            undoes.append(f"{donor or '?'}: {fe_raw}")
        reval = str(r.get("revalidated") or r.get("re_validation") or "").strip().lower()
        verdict_raw = str(r.get("verdict") or "").strip()
        verdict = " ".join(verdict_raw.split()).lower()
        verdict_key = re.sub(r"[\s_]+", "-", verdict)
        verdict_token = _ledger_verdict_token(verdict_key)
        legacy_token = (not verdict_token) and _ledger_verdict_token(
            verdict_key, INTEGRATION_LEDGER_LEGACY_VERDICTS)
        edits = verdict_token in ("port", "synthesize")
        if edits:
            edit_rows += 1
        # The edit CLASS is derived from the verdict cell, so a ledger that
        # omits the column or leaves its cells empty makes every row look like
        # a non-edit: no invalid_ports can fire and the Rule 1B port gate is
        # silently bypassed (F125). Only a ledger that carries neither the
        # verdict nor the revalidated column is the tolerated legacy shape.
        if not verdict and (has_verdict_column or has_revalidated_column):
            missing_verdict.append(donor or "?")
        elif verdict and not (verdict_token or legacy_token):
            invalid_verdict.append(f"{donor or '?'}: verdict={verdict_raw}")
        if not edits and not reval:
            missing_revalidated.append(donor or "?")
        # The prompt: `revalidated` is mandatory on EVERY row and records the
        # Rule 1B result, confirmed or rejected. A keep-self row carrying an
        # uninterpretable value ("bogus") used to pass both checks: it is not
        # a missing port verdict, but it is not a Rule 1B disposition either.
        if has_revalidated_column and reval and reval not in ("confirmed", "rejected"):
            invalid_revalidated.append(f"{donor or '?'}: verdict={verdict or '?'}, "
                                       f"revalidated={reval}")
        if has_revalidated_column and edits and reval != "confirmed":
            invalid_ports.append(f"{donor or '?'}: verdict={verdict or '?'}, "
                                 f"revalidated={reval or 'missing'}")
    absent = [d for d in donors if d and d not in seen_donors]
    legacy = bool(rows) and not has_revalidated_column
    return {"rows": len(rows), "sizes": dict(sizes), "missing_artifact": missing_artifact,
            "missing_finding": missing_finding, "undoes": undoes, "donors_absent": absent,
            "missing_revalidated": missing_revalidated, "invalid_ports": invalid_ports,
            "invalid_revalidated": invalid_revalidated,
            "missing_verdict": missing_verdict,
            "invalid_verdict": invalid_verdict,
            "invalid_size": invalid_size,
            "legacy_no_revalidated": legacy,
            # A legacy (no `revalidated` column) table is tolerated only when it
            # carries no edit row; a `port`/`synthesize` row there is an outright
            # Rule 1B failure, not the "legacy ledger" warning.
            "legacy_ports": legacy and edit_rows > 0,
            "both_levels": bool(sizes.get("small") and sizes.get("large")),
            "expect_both_levels": bool(expect_both_levels)}


def rewrite_pool_levels(ctx: Ctx, r: int) -> dict:
    """The rewrite levels staged in this round: {level: [run ids]}."""
    out = {}
    for rec in (ctx.state.get("runs") or {}).values():
        if rec.get("kind") != "rewrite" or int(rec.get("round") or 0) != int(r):
            continue
        out.setdefault(str(rec.get("rewrite_level") or ""), []).append(rec.get("id"))
    return out


def add_stage_quality_checks(ctx: Ctx, rec: dict, before_sources: list, after_sources: list,
                             pkg: Path, label: str, errs: list, warns: list) -> None:
    """The language pass + the "no NEW finding-tier family" comparison."""
    check_language_pass(ctx, rec, pkg, label, errs, warns)
    # A caption the format fixer MERGED changes how the caption's text is read
    # (a continuation paragraph becomes part of its legend), so a rule the fixer
    # itself gained rows for is attributed to the normalizer, not to this
    # stage's edit -- reported as a warning that names the FORMAT_FIX artifact.
    merged_captions = any(
        "multi-paragraph caption" in str(change)
        for doc in ((rec.get("format_fix") or {}).get("documents") or [])
        for change in (doc.get("changes") or []))
    reclassified = set(rec.get("format_fix_rules_introduced") or ()) if merged_captions else set()
    rerrs, rwarns = scan_regression_problems(ctx, before_sources, after_sources, label,
                                             fixer_reclassified=reclassified)
    errs.extend(rerrs)
    warns.extend(rwarns)
    # E-MAIL CONTACT FACTS: a package may not infer/replace an address. The
    # input corpus (the pristine base, raw data and the other read-only inputs)
    # is the in-corpus evidence; a web-search correction needs the package's own
    # work/EMAIL_VERIFICATION.json row. The same gate runs for rewrite, revise
    # and integrate, so no package-producing arm can slip a guessed domain into
    # the pool. `code/` in the run sandbox is EDITABLE revision content, so it
    # is deliberately not an evidence source here: the pristine `base/` copy is.
    # An integration may also carry a donor's address: every donor passed this
    # same gate before it entered the pool.
    evidence_sources = []
    try:
        sb = ctx.sandbox_of(rec)
    except Exception:                                              # noqa: BLE001
        sb = None
    if sb is not None:
        for area in ("non_revised", "raw_data", "base"):
            d = Path(sb) / area
            if d.exists():
                evidence_sources.append((d, "", ()))
        if rec.get("kind") == "integrate":
            d = Path(sb) / "others"
            if d.exists():
                evidence_sources.append((d, "", ()))
    email_errs, email_warns = email_address_change_problems(
        before_sources, after_sources, pkg, label,
        evidence_sources=evidence_sources)
    errs.extend(email_errs)
    warns.extend(email_warns)
    fact_errs, fact_warns = fact_token_change_problems(
        before_sources, after_sources, pkg, label,
        evidence_sources=evidence_sources)
    errs.extend(fact_errs)
    warns.extend(fact_warns)
    todo_errs, todo_warns = manual_todo_gate(pkg, mode=author_to_complete_mode_of(ctx))
    errs.extend(todo_errs)
    warns.extend(todo_warns)


def audit_effect_summary(split: dict) -> dict:
    """The audit statistics recorded on the run (pure, testable).

    `kept` is the frozen findings the auditor did NOT drop -- exactly the
    confirmed ones -- and `added` is a disjoint set of new AU-* findings. The
    record used to subtract `added` from `kept`, which made a run with one drop
    and two adds report 7 confirmed out of 10 frozen findings, and could go
    negative once the auditor added more findings than were kept.
    """
    return {"confirmed": len(split["kept"]),
            "dropped": len(split["dropped"]),
            "added": len(split["added"]),
            "effective": len(split["effective"])}


def apply_audit_to_findings(findings, audit) -> dict:
    """Split a finding list by an audit record (pure, testable)."""
    drops = {str(d.get("id") or "").strip()
             for d in ((audit or {}).get("dispositions") or []) if isinstance(d, dict)
             and str(d.get("verdict") or "").strip().lower() == "drop"}
    adds = [f for f in ((audit or {}).get("adds") or []) if isinstance(f, dict)]
    kept, dropped = [], []
    for f in (findings or []):
        if not isinstance(f, dict):
            continue
        (dropped if str(f.get("id") or "").strip() in drops else kept).append(f)
    return {"kept": kept, "dropped": dropped, "added": adds,
            "effective": kept + adds}


def _frozen_review_findings(sb: Path) -> list:
    out = []
    for rel in (FINDINGS_REL, "guided_review/round2/findings_extra.json"):
        fj = read_json(sb / rel, revive=False, lenient=True)      # agent-written
        if isinstance(fj, dict):
            for f in fj.get("findings") or []:
                if isinstance(f, dict):
                    out.append(f)
    return out


def _probe_audit_verdict(row) -> str:
    """The verdict token of one PROBE_AUDIT row ("" when none is stated).

    The prompt names the columns `probe id | reviewer's disposition | your
    verdict | evidence`; only the row's OWN verdict/disposition column decides
    the disposition. Reading every cell let a blank verdict pass because its
    evidence cell began "stands ...", so no probe was actually decided (F13).
    """
    keys = [k for k in row if "verdict" in str(k or "").strip().lower()]
    if not keys:
        keys = [k for k in row
                if "disposition" in str(k or "").strip().lower()
                and "reviewer" not in str(k or "").strip().lower()]
    for k in keys:
        cell = " ".join(str(row.get(k) or "").split())
        # The prompt documents the verdict as a backticked `stands`, so a
        # session copying that spelling wrote a leading backtick and the row
        # was reported as "carries no verdict" (F144). Compare the cell without
        # its markdown emphasis decoration; the returned verdict keeps the
        # cell's own text.
        low = cell.strip("`*_~ ").lower()
        if low.startswith(("stands", "needs-evidence", "needs evidence")):
            return cell
    return ""


def probe_audit_problems(sb: Path) -> list:
    """Errors for the auditor's attack on the discovery round's probe rows.

    The auditor exists to attack the reviewer's boilerplate closures, but the
    discovery round's probe dispositions were outside its surface: a probe
    closed "no anomalies -- checked: <locations>" with nothing checked, or one
    blanket sentence shared by 25 rows, was never audited. When the frozen
    review carries probe rows the auditor disposes them one row each in
    `audit/PROBE_AUDIT.md` (`stands` / `needs-evidence`). AGENTS Rule 1 makes
    the audit disposition-only: a real probe defect is recorded in
    `audit/UNRESOLVED.md` as an observation, never promoted to an `AU-*` row
    (any non-empty `adds` is rejected by `audit_artifact_problems`).
    """
    ids = discovery_probe_result_ids(sb)
    if not ids:
        return []
    head = ", ".join(ids[:5]) + (" ..." if len(ids) > 5 else "")
    path = sb / "audit" / "PROBE_AUDIT.md"
    if not _discovery_nonempty(path):
        return [f"guided_review/round2/probe_results.md carries {len(ids)} probe disposition(s) "
                f"({head}) but audit/PROBE_AUDIT.md is missing or empty: the auditor must "
                f"attack the GUIDED review's discovery-probe closures (D2/D3 -- not the "
                f"cold-start review) one row each (verdict `stands` / "
                f"`needs-evidence`), exactly like the reviewer's "
                f"finding-tier rows -- a blanket 'no anomalies' is the same boilerplate this "
                f"stage exists to audit"]
    errors = []
    seen, verdictless, promoted, unevidenced = set(), [], [], []
    for r in _discovery_rows(path):
        m = DISCOVERY_PROBE_ID_RE.search(_row_text(r))
        if not m:
            continue
        pid = m.group(0)
        seen.add(pid)
        verdict = _probe_audit_verdict(r)
        if not verdict:
            verdictless.append(pid)
        elif verdict.strip("`*_~ ").lower().startswith(("needs-evidence", "needs evidence")):
            # `needs-evidence` must say exactly what evidence the closure lacks.
            # A bare verdict passed, so the probe audit could itself be the
            # boilerplate closure it exists to attack (F95-20261126). The
            # explicit evidence column OR the verdict's own tail may carry it.
            tail = re.sub(r"(?i)^needs[-\s]+evidence\b", "",
                          verdict.strip("`*_~ ")).strip(" :;,-")
            cells = []
            for k, v in r.items():
                if re.search(r"(?i)\b(evidence|reason)\b", str(k or "")):
                    cell = " ".join(str(v or "").split())
                    if cell:
                        cells.append(cell)
            evidence = " ".join(x for x in ([tail] + cells) if x).strip()
            if not (_audit_rederivation_named(evidence)
                    and not _reason_is_generic_filler(evidence)):
                unevidenced.append(pid)
        if re.search(r"\bpromoted\s+to\s+AU-", _row_text(r), re.I):
            promoted.append(pid)
    missing = [p for p in ids if p not in seen]
    if missing:
        errors.append(
            f"audit/PROBE_AUDIT.md does not dispose probe(s) "
            f"{', '.join(missing[:6])}" + (" ..." if len(missing) > 6 else "")
            + ": one row per probe result, with the verdict `stands` / "
              "`needs-evidence`")
    if verdictless:
        errors.append(
            f"audit/PROBE_AUDIT.md row(s) {', '.join(verdictless[:6])} carry no verdict: state "
            f"`stands` (the reviewer's disposition is rule-specific and stands) or "
            f"`needs-evidence` (say what evidence the closure lacks)")
    if unevidenced:
        errors.append(
            f"audit/PROBE_AUDIT.md row(s) {', '.join(unevidenced[:6])} say `needs-evidence` "
            f"without naming the missing evidence: state exactly what the closure lacks "
            f"(the location or artifact it does not show), not the bare verdict")
    if promoted:
        errors.append(
            f"audit/PROBE_AUDIT.md row(s) {', '.join(sorted(promoted)[:6])} use the retired "
            f"'promoted to AU-xxx' verdict: this audit adds no findings, so record the observed "
            f"defect in audit/UNRESOLVED.md instead")
    return errors


def postcheck_audit(ctx: Ctx, rec: dict):
    """The auditor's deliverable: a complete, evidenced disposition of the review."""
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "audit", errs, warns, sb=sb)
    _unresolved = sb / "audit" / "UNRESOLVED.md"
    if _unresolved.is_symlink() or (_unresolved.exists() and not _unresolved.is_file()):
        errs.append("audit/UNRESOLVED.md is a symlink or not a regular file: the next review "
                    "would copy the link target's bytes as the audit's observations")
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    frozen = _frozen_review_findings(sb)
    frozen_ids = [str(f.get("id") or "").strip() for f in frozen if str(f.get("id") or "").strip()]
    aj = sb / "audit" / "audit.json"
    if not aj.is_file():
        errs.append("audit/audit.json is missing: the auditor's dispositions are the deliverable "
                    "the revisers consume (one row per frozen finding id; unresolved "
                    "observations belong in audit/UNRESOLVED.md, never in an `AU-` adds row)")
    else:
        audit = read_json(aj, revive=False, lenient=True)         # agent-written
        # The authoritative gate must enforce the SAME schema the prompt states
        # and the selfcheck previews: a `round` copied from another round (or
        # absent), and absent `counts`/`notes`, are problems here, not only in
        # the pre-flight.
        problems = audit_artifact_problems(audit, frozen_ids,
                                           expected_round=rec.get("round"))
        problems += audit_drop_locator_problems(audit, sb / "base")
        coverage_problems = audit_coverage_problems(audit, frozen, sb=sb)
        problems += coverage_problems
        errs.extend(problems)
        if not problems:
            split = apply_audit_to_findings(frozen, audit)
            rec["audit_effect"] = dict(
                audit_effect_summary(split),
                dropped_ids=[str(f.get("id")) for f in split["dropped"]],
                added_ids=[str(f.get("id")) for f in split["added"]],
            )
            if split["dropped"]:
                warns.append(
                    f"the auditor dropped {len(split['dropped'])} of the frozen review's "
                    f"findings ({', '.join(rec['audit_effect']['dropped_ids'][:5])}) -- each "
                    f"drop carries evidence in audit/audit.json; the revisers will not see them")
            if split["added"]:
                warns.append(f"the auditor added {len(split['added'])} finding(s) "
                             f"({', '.join(rec['audit_effect']['added_ids'][:5])}) that the "
                             f"revisers must resolve")
            m = marker or {}
            if is_int(m.get("findings_total")) and int(m["findings_total"]) != len(frozen_ids):
                warns.append(f"marker findings_total={m['findings_total']} but the frozen review "
                             f"lists {len(frozen_ids)} id(s)")
    if not (sb / "audit" / "AUDIT.md").is_file():
        warns.append("audit/AUDIT.md (the human-readable disposition record) was not found; a "
                     "dropped finding must stay re-checkable by a human")
    # The discovery round's probe rows are dispositions too: the auditor attacks
    # each of them (or says why it could not), one row per probe.
    errs.extend(probe_audit_problems(sb))
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def postcheck_review(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "guided_review", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    fp = sb / FINDINGS_REL
    if not fp.is_file():
        errs.append(f"{FINDINGS_REL} is missing (it is the deliverable Phase 2 consumes)")
    else:
        fj = read_json(fp, revive=False, lenient=True)  # agent-written
        if not isinstance(fj, dict):
            errs.append(f"{FINDINGS_REL} does not parse as a JSON object")
        else:
            if not isinstance(fj.get("findings"), list):
                errs.append(f"{FINDINGS_REL} has no 'findings' list")
            elif not fj["findings"]:
                warns.append(f"{FINDINGS_REL} lists zero findings (valid only if the corpus is "
                            f"genuinely clean; check the coverage table)")
            _round = int(rec.get("round") or 1)
            check_review_contract(
                ctx, sb, fj, errs, warns,
                scope=round_review_scope(ctx, _round),
                # The SAME predicate the prompt used: a scoped round plans no
                # split session, so the postcheck must not demand part A's
                # mechanical artifacts from a review the prompt called single.
                split=review_split_for_round(ctx, _round))
            if journal_has_feedback(ctx) and not journal_is_scoped(ctx):
                # `llm` mode has a feedback ledger too, and the review block
                # tells it to reconcile every concern; skipping the coverage
                # check let a session silently drop the whole ledger and pass.
                errs.extend(journal_review_coverage_problems(ctx, rec, sb, fj))
            # The prior-audit record is the previous auditor's handoff: every
            # observation line must get exactly one visible disposition. The
            # staged file was hash-checked but never bound to an output, so a
            # review could ignore the entire handoff and still pass (PR151-012).
            # Under a split, only part B holds the merged frozen list; A's rows
            # are checked there after the merge below.
            if review_split_of(ctx) == "off":
                errs.extend(prior_audit_disposition_problems(sb, fj))
    # DISPOSITION QUALITY: the reviewer's own decision tables. Recorded always;
    # it FAILS the attempt only under `setup --strict-artifacts on`, and
    # `decide --residual-gate` refuses to certify a run that carries it.
    check_artifact_quality(ctx, rec, sb, errs, warns)
    rec["residual"] = placeholder_residual_report(ctx, sb, [(sb / "base", "", ())],
                                                  "review", enforce=False, errs=errs, warns=warns)
    if word_docs_present([sb / "base"]):
        check_visual_artifact(sb / VISUAL_ARTIFACT_REVIEW,
                              f"the visual-inspection record {VISUAL_ARTIFACT_REVIEW}",
                              errs, warns, sandbox=sb, render_roots=[sb / GUIDED_REVIEW_DIR])
    # THE DISCOVERY ROUND'S CONTRACT (D0-D5): the phase's deliverables are
    # quality-checked, not just existence-checked (see
    # `discovery_contract_problems`). The problems follow the review's
    # `--strict-artifacts` policy -- fail by default, warn under
    # `--strict-artifacts off` -- and the list is recorded for
    # `decide --residual-gate`. A "formatting-writing" round never runs the
    # phase, and under a phases/aspects split only session B carries it.
    # Session A of a split review is the non-discovery half: B carries D0-D5,
    # so A's missing artifacts are expected too.
    _split_a = (review_split_of(ctx) != "off"
                and str(rec.get("id") or "") != rid_guided_review_b(
                    int(rec.get("round") or 1)))
    if review_owes_discovery(ctx, rec):
        rec["discovery_contract"] = check_discovery_contract(ctx, sb, errs, warns)
    elif (round_review_scope(ctx, int(rec.get("round") or 1)) == "full"
          and not _split_a
          and not any((sb / rel).exists() for rel in DISCOVERY_RELS)):
        # A formatting-writing round's prompt FORBIDS D0-D5, so warning that the
        # phase "cannot be verified" is false; only a full-scope pass that owes
        # the phase may be warned (F10).
        warns.append("no discovery-round artifact under guided_review/round2/ -- the D0-D5 phase cannot "
                     "be verified")
    _check_pristine_copy(ctx, rec, pristine_dirname(ctx.sandbox_of(rec)), errs)
    errs.extend(input_mismatches(ctx, rec))
    # SPLIT REVIEW: this is part B, so the two sessions' findings are merged into
    # ONE frozen list here (A's ids must survive; the union must dispose every
    # check id both sessions were given). This lives in the REVIEW postcheck: the
    # dispatcher routes a revise record to postcheck_revise, so the guard can
    # never fire there and the merge would never run at all.
    if not errs and review_split_of(ctx) != "off" and rec.get("id") == rid_guided_review_b(
            int(rec.get("round") or 1)):
        try:
            m = merge_review_parts(ctx, rec)
            rec["review_merge"] = m
            a_ids = set(frozen_finding_ids(ctx, ctx.run(rid_guided_review(int(rec["round"]))) or {}))
            merged_ids = set(frozen_finding_ids(ctx, rec))
            missing = sorted(a_ids - merged_ids)
            if missing:
                errs.append(f"the split-review merge lost {len(missing)} finding id(s) from "
                            f"session A: {', '.join(missing[:5])}")
            _merged_fj = read_json(sb / GUIDED_REVIEW_DIR / "findings.json",
                                   revive=False, lenient=True)
            if isinstance(_merged_fj, dict):
                errs.extend(prior_audit_disposition_problems(sb, _merged_fj))
            print(f"[review] split merge: {m['from_a']} finding(s) from session A + "
                  f"{m['from_b']} from session B -> {len(merged_ids)} frozen id(s)"
                  + (f"; id remap {m['id_remap']}" if m["id_remap"] else ""))
        except Exception as e:                                        # noqa: BLE001
            errs.append(f"the split-review merge failed ({type(e).__name__}: {e})")
    return (not errs), errs, warns, None


M30_HIERARCHY_REL = "work/M30_hierarchy_reconciliation.md"

# The documented disposition vocabulary: `OK -- <the reconciling reason>`,
# `contradiction -- <finding id>` or `unable -- <what is missing>` (ASCII dash
# or the em/en dash the seed's own example uses). An arbitrary non-empty cell
# ("x") recorded no comparison at all.
_M30_DISPOSITION_OK_RE = re.compile(
    r"(?i)^(?:ok|contradiction|unable)\s*(?:--|—|–)\s*\S")


def _m30_row_key(row: dict) -> tuple:
    """The identity of one seeded M30 row (all non-disposition evidence cells).

    Row IDENTITY, not the row count: a candidate copy that keeps one seeded
    row and drops the other two is not the same ledger, even though the one row
    it keeps is disposed (F01).
    """
    return tuple(re.sub(r"\s+", " ", str(row.get(c) or "")).strip().lower()
                 for c in ("#", "document", "kind", "number", "unit", "sentence",
                           "candidate producer"))


def _m30_ledger_state(path: Path) -> dict:
    """{block_problems, actionable, empty, readable, rows, bad_dispositions}."""
    block_problems = []
    actionable = empty = 0
    rows, bad_dispositions = [], []
    text = read_text_bounded(path)
    blocks = parse_markdown_blocks(path) if text is not None else []
    # A zero-byte ledger, an unreadable one, or prose without ONE table is not
    # "nothing to report": it is missing evidence, and the old all-zero state
    # silently removed the gate (F02). `readable` carries that fact to the
    # caller so a copy that cannot be ranked is never accepted as clean.
    readable = bool(text is not None and blocks)
    for block in blocks:
        if not block["rows"]:
            continue
        block_problems += disposition_artifact_problems(
            block["rows"], block.get("widths"), len(block["header"]))
        for row in block["rows"]:
            producer = str(row.get("candidate producer") or "").strip()
            # A row the scan already recorded as "no shipped producer" is not an
            # agent task; the rows that still need a disposition are the ones
            # with a real candidate.
            if producer and not producer.startswith("(no shipped table column"):
                actionable += 1
                rows.append(_m30_row_key(row))
                disposition = str(row.get("disposition") or "").strip()
                if not disposition:
                    empty += 1
                elif not _M30_DISPOSITION_OK_RE.match(disposition):
                    bad_dispositions.append(disposition)
    return {"block_problems": block_problems, "actionable": actionable,
            "empty": empty, "readable": readable, "rows": rows,
            "bad_dispositions": bad_dispositions}


def _m30_identities_from_pack(scans):
    """The seeded row identities a CODE_SCANS-shaped pack records, or None.

    None means the pack is missing/unreadable/has no hierarchy list (the
    comparison cannot be checked); [] means it is a readable pack with no
    actionable hierarchy rows (a clean scan, no comparison owed).
    """
    if not isinstance(scans, dict):
        return None
    hierarchy = scans.get("hierarchy")
    rows = hierarchy.get("rows") if isinstance(hierarchy, dict) else None
    if not isinstance(rows, list):
        return None
    h_rows = [{"document": r.get("document"), "kind": r.get("kind"),
               "number": r.get("number"), "unit": r.get("unit") or "",
               "sentence": (r.get("sentence") or "")[:110],
               "candidate producer": r.get("candidate producer"),
               "producer summary": r.get("producer summary"),
               "seed check": r.get("seed check")}
              for r in rows if isinstance(r, dict)]
    text = _evidence_artifact_table(
        h_rows, ["document", "kind", "number", "unit", "sentence",
                 "candidate producer", "producer summary", "seed check"], "")
    out = []
    for block in _markdown_blocks_from_text(text):
        for row in block["rows"]:
            producer = str(row.get("candidate producer") or "").strip()
            if producer and not producer.startswith("(no shipped table column"):
                out.append(_m30_row_key(row))
    return out


def _m30_seed_reference_state(sb: Path) -> tuple:
    """(row identities, reference_available, reference_label) from the PIN.

    The seed file is also the documented answer ("dispose every seeded row in
    place"), so it cannot be its own reference: a session that rewrites the
    sandbox seed down to one disposed row dropped the other seeded rows with no
    error (R04). R04 made the live `work/CODE_SCANS.json` the reference, but
    that file is still agent-writable, so truncating both it and the ledger
    passed the gate (F39). `seed_evidence_pack` now writes the same hierarchy
    payload to `m30_seed_pin_path(sb)` BESIDE the sandbox, outside the agent's
    tree; that pin is read first.
    `reference_available` distinguishes "the pack records no rows" (a clean scan,
    no comparison owed) from "the reference is missing/unreadable" (the
    comparison cannot be checked and must be reported). A real session sandbox
    (one carrying PROMPT.md) whose pin is missing does NOT fall back to the
    agent-writable live seed; only a PROMPT-less unit fixture does.
    """
    sb = Path(sb)
    pin = m30_seed_pin_path(sb)
    identities = _m30_identities_from_pack(read_json(pin, revive=False, lenient=False))
    if identities is not None:
        return identities, True, str(pin)
    if (sb / "PROMPT.md").is_file():
        return [], False, str(pin)
    identities = _m30_identities_from_pack(
        read_json(sb / "work" / "CODE_SCANS.json", revive=False, lenient=True))
    if identities is not None:
        return identities, True, "work/CODE_SCANS.json"
    return [], False, str(pin)




def postcheck_revise(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "revise", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    rev = sb / REVISED_DIR
    ff = _format_fix_stage_package(ctx, rec, rev, warns, errs)
    if (ff or {}).get("skipped") == "symlinked package root":
        # Everything after this point repairs the package by writing into it; a
        # symlinked root would carry every recovery copy outside the sandbox.
        return False, errs, warns, None
    if not (rev.is_dir() and any(rev.iterdir())):
        errs.append("revised/ is missing or empty (a non-empty revised/ is required, though it is "
                    "not by itself a completion signal)")
    # Under `readme` (the default) the manual list is the README, not
    # MANUAL_STEPS.md: counting only the latter reported a correct readme-mode
    # package's item count as unknown (F21).
    _manual_rel = handoff_target(author_to_complete_mode_of(ctx))
    _m_rev = count_manual_steps(rev / _manual_rel)
    _m_sb = count_manual_steps(sb / _manual_rel)
    if _m_rev == MANUAL_STEPS_UNREADABLE or _m_sb == MANUAL_STEPS_UNREADABLE:
        warns.append(f"{_manual_rel} exists but could not be read (unreadable, oversized or "
                     f"a symlink); its manual-item count is UNKNOWN, not 0")
    if _m_rev is None and _m_sb is None:
        if not _zero_item_handoff_package(author_to_complete_mode_of(ctx), marker):
            warns.append(f"{_manual_rel} not found under revised/ (the decision report will show "
                         f"the manual-item count as unknown; the count is reported only and never "
                         f"ranked)")
    # The revision ledger is the deliverable that proves "no finding silently
    # dropped": require the machine-readable one, and ask for a human-readable
    # counterpart.
    _frozen_total = frozen_findings_total(ctx, rec)
    _frozen_exists = (ctx.sandbox_of(rec) / FINDINGS_REL).exists()
    _frozen_error = None
    if _frozen_exists and _frozen_total is None:
        _frozen_error = (f"{FINDINGS_REL} is present but is not a valid finding "
                         f"list (the document or its 'findings' member is "
                         f"malformed); the revision ledger cannot be accepted as "
                         f"an all-clean ledger (F010)")
    lerrs, lwarns = revision_ledger_problems(
        rev, frozen_finding_ids(ctx, rec), _frozen_total,
        frozen_error=_frozen_error)
    errs.extend(lerrs)
    warns.extend(lwarns)
    # WHOLE-PARAGRAPH RE-READ (2026-10-19): a revision that edits only the
    # quoted sentence can leave the paragraph's other sentence contradicting it
    # (the round-2 "chiefly accompanied by" and "near-invariance" cases). Ask for
    # one REREAD note per fixed finding; a missing note is reported, not gated
    # (the audit may still find the residue).
    try:
        _rr = read_json(rev / "revision_report.json", revive=False, lenient=True) or {}
        # The ledger contract accepts a BARE LIST of rows as well as a mapping:
        # calling .get on the list degraded this whole check to a warning.
        if isinstance(_rr, list):
            _rows = _rr
        elif isinstance(_rr, dict):
            _rows = _rr.get("ledger") or _rr.get("findings") or _rr.get("coverage") or []
        else:
            _rows = []
        _fixed = [str(r.get("id")) for r in _rows if isinstance(r, dict)
                  and str(r.get("final_status") or r.get("status") or "") in
                  ("fixed", "fixed-with-caveat")]
        _notes = list((rev / "work").glob("REREAD_*.md"))
        _missing = [fid for fid in _fixed
                    if not any(_finding_id_mentioned(fid, q.name) for q in _notes)]
        if _missing:
            warns.append(
                f"{len(_missing)} fixed finding(s) have no revised/work/REREAD_<id>.md "
                f"note ({', '.join(_missing[:6])}): a sentence-local edit must re-read "
                f"the containing paragraph and its neighbour, or the next round will find "
                f"the contradiction the edit left behind")
    except Exception as e:                                            # noqa: BLE001
        warns.append(f"the REREAD-note check could not read the revision ledger "
                     f"({type(e).__name__}: {e}); the whole-paragraph re-read is not "
                     f"verified for this stage")
    # REWRITE-PARITY EVIDENCE: the frozen review may carry the classes a
    # from-scratch rewrite fixes as it goes (M25-M30) and the scope-level
    # architecture findings (J5). Their fixes have their own required
    # artifacts (E11): the convention re-run for M26, and one RESTRUCTURE note
    # per J5 scope. Absence is reported here; the ledger and the residue gate
    # carry the final judgement.
    # THE AUDITED LIST, exactly as the pre-flight and `consumed_findings` read
    # it: the frozen review minus the auditor's DROPS plus its adds. Reading
    # `_frozen_review_findings` here and only appending the adds kept an
    # auditor-dropped M30/M26/J5 finding alive for this postcheck, so a drop
    # could force an artifact for a finding nobody had to act on and the
    # session's own pre-flight disagreed with the gate (F05).
    frozen_all = findings_from_sandbox(sb, sandbox_audit_record(sb))
    # REMOVAL ACCOUNTING. Insertions and deletions are ON by default and stay
    # the reviser's call, so a removed sentence is not failed here. What IS
    # failed is a ledger that reports the removal as `fixed`: the package does
    # not contain that repair, and the run would then self-report a claim it no
    # longer carries (a run certified fixes for findings whose quoted sentences
    # had been deleted). A removal recorded as
    # `manual-required`/`discarded` passes with a warning that carries the
    # removed claim to the author. The audit's fact gate is numeric/identifier
    # only, so this anchors on the finding itself.
    _removals = finding_removal_problems(
        sb / "base", rev, frozen_all,
        # No id filter: `frozen_all` is the SANDBOX's audited copy, which can
        # legitimately differ from the run record's id list. Filtering the
        # status map by the run record would leave a sandbox-only id with no
        # status and read an honest `manual-required` row as a missing one.
        final_status=revision_ledger_final_status(rev),
        exempt_removed=pipeline_removed_sentences(rec, with_document=True),
        # Under `author_to_complete: document` a required hand-off marker must
        # survive, so the finding-side helper must not exempt its deletion
        # either (F118).
        allow_marker_delete=author_to_complete_mode_of(ctx) in ("readme", "off"))
    _removal_errs, _removal_warns = finding_removal_messages(_removals, f"{REVISED_DIR}/")
    errs.extend(_removal_errs)
    warns.extend(_removal_warns)
    checks_in = {str(f.get("check") or "").strip().upper() for f in frozen_all}
    if "M26" in checks_in:
        style = rev / "work"
        if not any(style.glob("STYLE_VARIANTS.*")) and not (style / "STYLE_CONVENTIONS.md").is_file():
            warns.append("the frozen review carries M26 house-style convention findings but "
                         "revised/work/ has no STYLE_VARIANTS.* / STYLE_CONVENTIONS.md with "
                         "the M26 convention re-run (E11); the corpus-wide completion of a "
                         "convention must be provable, not asserted")
    j5_ids = [str(f.get("id") or "").strip() for f in frozen_all
              if str(f.get("check") or "").strip().upper() == "J5"]
    if j5_ids:
        notes = list((rev / "work").glob("RESTRUCTURE_*.md"))
        if not notes:
            warns.append(f"the frozen review carries {len(j5_ids)} J5 architecture finding(s) "
                         f"but revised/work/ has no RESTRUCTURE_<finding-id>.md note: E11 "
                         f"requires one per scope (BEFORE/AFTER outline, moved paragraphs, "
                         f"diff hunk ids, preservation check)")
        else:
            missing_notes = [fid for fid in j5_ids
                             if not any(_finding_id_mentioned(fid, p.name) for p in notes)]
            if missing_notes:
                warns.append(f"J5 finding(s) {missing_notes} have no RESTRUCTURE_<id>.md note "
                             f"under revised/work/: every restructuring must be re-checkable")
    # M30 (source-hierarchy reconciliation): the evidence is the stage's own
    # seeded ledger. Every row disposed means the revision looked at the written
    # value AND its producer; an empty disposition cell means the comparison the
    # finding rests on was never recorded (rule E12). Shared with the pre-flight
    # so the two verdicts agree (see `m30_hierarchy_problems`).
    _m30_errs, _m30_warns = m30_hierarchy_problems(sb, frozen_all, pkg=REVISED_DIR)
    errs.extend(_m30_errs)
    warns.extend(_m30_warns)
    if not (rev / "CHANGELOG.md").is_file() and not (rev / "REVISION_REPORT.md").is_file():
        warns.append("neither revised/CHANGELOG.md nor revised/REVISION_REPORT.md was found "
                     "(the human-readable ledger/change log)")
    summ = rec.get("summary") or {}
    for key in ("findings_total", "fixed", "critical_remaining", "writing_remaining",
                "manual_items"):
        if not is_int(summ.get(key)):
            warns.append(f"marker summary.{key} is missing/not an integer "
                         f"(the reported quality/tie-break numbers need it)")
        elif int(summ[key]) < 0:
            warns.append(f"marker summary.{key}={summ[key]} is NEGATIVE; it is ignored for the "
                         f"tie-break and must be corrected in the final report")
    tiebreak_selfreport_warnings(ctx, rec, summ, warns)
    # Recovery BEFORE the document-set comparison: restore every base file the
    # agent dropped (any type) so the invariant holds by construction, and the
    # drop is reported instead of costing another agent session.
    rec["backfill"] = backfill_missing_files(ctx, rec, [(sb / "base", "", ())], warns)
    errs.extend(f"document recovery failed: {e}" for e in rec["backfill"]["unresolved"])
    # A restored base file may reintroduce the dangling reference the earlier
    # PKG-2 strip removed; re-scan before the content policy compares the pack.
    restrip_after_backfill(ctx, rec, rev, warns)
    # The benchmark-only strict policy (no-op unless the operator disabled one):
    # the delivered sentences must still correspond to the base's.
    _edit_ins, _edit_del = content_edit_policy_allowed(ctx, rec)
    _edit_prefer = prefer_rewrite_allowed(ctx, rec)
    _edit_removable = soft_deletions_allowed(ctx, rec)
    _edit_retention = match_rewrites_by_content_retention_allowed(ctx, rec)
    errs.extend(content_edit_problems(ctx, sb / "base", rev, "revise",
                                      exempt_removed=pipeline_removed_sentences(
                                          rec, with_document=True),
                                      insertions_allowed=_edit_ins,
                                      deletions_allowed=_edit_del,
                                      prefer_rewrite=_edit_prefer,
                                      soft_deletions=_edit_removable,
                                      content_retention_flag=_edit_retention))
    if fact_survival_required(_edit_ins, _edit_del):
        # No mode that permits a deletion has a unit-level check on it, so this
        # is the gate that stops a deletion from taking a value or identifier
        # with it (D8).
        errs.extend(fact_preservation_problems(
            sb / "base", rev, "revise",
            exempt_removed=pipeline_removed_sentences(rec, with_document=True)))
    errs.extend(identity_typo_problems(rev, "revise"))
    # AFTER the recovery, so the READ-ONLY raw-data directory ends up exactly as
    # the untouched original has it -- never as the base (or a donor) left it.
    rec["raw_data"] = verify_readonly_raw_data(ctx, rev, warns)
    errs.extend(rec["raw_data"].get("legacy_input_areas") or [])
    errs.extend(rec["raw_data"].get("readonly_failures") or [])
    # AFTER the read-only repair: the recorded token describes the package that
    # ships, not the one the agent left before the repair.
    _record_revision_token(rec, rev, warns, errs=errs,
                           pipeline_changed=bool((rec.get("format_fix") or {}).get("changes")))
    _caption_and_document_checks(ctx, rec, _rec_vid(rec), [(sb / "base", "", ())], errs, warns)
    if word_docs_present([rev]):
        check_visual_artifact(rev / "VISUAL_CHECK.md",
                              f"the visual-inspection record {VISUAL_ARTIFACT_REVISED}",
                              errs, warns, sandbox=sb, render_roots=[rev])
    # RESIDUALS: a `searchable` hand-off marker the pipeline could already answer
    # must not ship (the reviewer of a real run saw one carried into a submitted
    # cover letter although the answer was a recorded lookup away), and a number
    # in the abstract or a legend that no shipped table proves is reported.
    residual = placeholder_residual_report(ctx, sb, [(rev, "", CORPUS_EXCLUDE_TOP)],
                                           "revise", enforce=True, errs=errs, warns=warns)
    prov = number_provenance_report(sb, [(rev, "", CORPUS_EXCLUDE_TOP)])
    residual.update({"unsourced_numbers_in_abstract_legends": prov.get("unsourced", 0),
                     "proved_numbers": prov.get("proved", 0),
                     "unsourced_examples": prov.get("examples", [])})
    rec["residual"] = residual
    if prov.get("unsourced"):
        warns.append(f"{prov['unsourced']} number(s) in the abstract/legends are not proved by "
                     f"any shipped data table ({prov.get('proved', 0)} are) -- see "
                     f"work/NUMBERS_LEDGER.md and fill the `source` column, or record why the "
                     f"number cannot be sourced; `decide --residual-gate` lists them")
    if audit_enabled(ctx):
        effect = (review_audit_run(ctx, int(rec["round"])) or {}).get("audit_effect") or {}
        if effect:
            rec["audit_effect"] = effect
            if effect.get("dropped"):
                warns.append(f"this revision acted on the AUDITED list: the auditor dropped "
                             f"{effect['dropped']} frozen finding(s) "
                             f"({', '.join(effect.get('dropped_ids') or [])[:80]}) and added "
                             f"{effect.get('added', 0)}")
    # W-12: the language pass of this stage (one row per change + one coverage
    # row per step) and the "no NEW finding-tier family" comparison.
    add_stage_quality_checks(ctx, rec, [(sb / "base", "", ())],
                             [(rev, "", CORPUS_EXCLUDE_TOP)],
                             rev, "revise", errs, warns)
    # HARD check: Phase 2 must not touch the frozen guided_review/ copy.
    _check_pristine_copy(ctx, rec, pristine_dirname(ctx.sandbox_of(rec)), errs)
    errs.extend(input_mismatches(ctx, rec))
    if journal_is_scoped(ctx):
        # A major/minor revision may change the manuscript ONLY where a reviewer
        # concern requires it: every changed file must be named in the revision
        # ledger, and no file may be added or removed. The orchestrator's own
        # PKG-2 removal (a dangling reference edited out before this check) is
        # exempt and reported: the session neither made that edit nor could name
        # it.
        _pipe_files = [f.get("file") for f in
                       ((rec.get("reference_strip") or {}).get("files") or [])
                       if f.get("removed") or f.get("removed_links")]
        if _pipe_files:
            warns.append("the orchestrator removed a dangling reference (PKG-2) from "
                         + ", ".join(f"`{f}`" for f in _pipe_files[:4])
                         + " -- a submission-surface repair, not a concern-driven edit; the "
                           "removed sentences are in the run record (reference_strip)")
        errs.extend(scoped_scope_problems(
            ctx, sb, rev, pipeline_changed=_pipe_files,
            removed=pipeline_removed_sentences(rec, with_document=True)))
    return (not errs), errs, warns, None


SPLIT_ID_RE = re.compile(r"^(?:FA|FB)-\d+")


def merge_review_parts(ctx: Ctx, rec_b: dict) -> dict:
    """Concatenate the two split review sessions into ONE frozen finding list.

    Deterministic and code-side: A's `findings.json` rows are kept verbatim, B's
    rows follow, id collisions get a `B-` prefix (recorded in the merge block),
    coverage tables are unioned by check id (A wins on a conflict, the conflict
    is recorded) and the discovery findings are concatenated. The merged file is
    written into B's `guided_review/`, which is the directory the revise sessions copy.
    """
    r = int(rec_b["round"])
    a_sb = ctx.sandbox_of(ctx.run(rid_guided_review(r)) or {"sandbox": f"runs/{rid_guided_review(r)}"})
    b_sb = ctx.sandbox_of(rec_b)
    a_json = read_json(a_sb / GUIDED_REVIEW_DIR / "findings.json", revive=False, lenient=True) or {}
    b_json = read_json(b_sb / GUIDED_REVIEW_DIR / "findings.json", revive=False, lenient=True) or {}
    a_items = [dict(f) for f in (a_json.get("findings") or []) if isinstance(f, dict)]
    b_items = [dict(f) for f in (b_json.get("findings") or []) if isinstance(f, dict)]
    seen = {str(f.get("id")) for f in a_items}

    def _dedup_key(row: dict) -> tuple:
        """(check, location, evidence prefix, severity, category): one defect.

        The check/class label is part of the identity: two distinct defect classes
        can quote the same sentence at the same location, and collapsing them by
        (location, evidence) alone would hand the reviser only one of them.

        The severity and category are part of it too: Rule 8 requires a defect's
        classification to be the same whichever finding role reported it, and a
        B row that files the SAME defect as CRITICAL must not be dropped as a
        duplicate of A's MAJOR row (F129) -- the merge would silently downgrade
        the frozen list by merge order alone.
        """
        loc = " ".join(str(row.get("location") or "").lower().split())
        ev = " ".join(str(row.get("evidence") or row.get("quote") or "").lower().split())
        check = " ".join(str(row.get("check") or "").lower().split())
        sev = " ".join(str(row.get("severity") or "").lower().split())
        cat = " ".join(str(row.get("category") if row.get("category") is not None else "")
                       .lower().split())
        return check, loc, ev[:80], sev, cat

    def _identity_key(row: dict) -> tuple:
        """The defect identity WITHOUT its classification (for the conflict note)."""
        return _dedup_key(row)[:3]

    a_keys = {_dedup_key(f) for f in a_items}
    a_by_identity = {}
    for f in a_items:
        a_by_identity.setdefault(_identity_key(f), []).append(f)
    remap = {}
    deduped = []
    classified = []
    b_kept = []
    for f in b_items:
        key = _identity_key(f)                    # the defect's identity (3-tuple)
        full = _dedup_key(f)                      # ... plus its classification
        if key != ("", "", "") and full in a_keys:
            # Both sessions found the same defect at the same place with the same
            # evidence: keep A's row (ids and coverage ride with it) instead of
            # handing the reviser two rows for one thing.
            deduped.append(str(f.get("id")))
            continue
        fid = str(f.get("id"))
        if fid in seen:
            new = f"B-{fid}"
            while new in seen:
                new = "B-" + new
            remap[fid] = new
            f["id"] = new
        if key != ("", "", "") and key in a_by_identity:
            # Same defect, DIFFERENT classification: the rows are not the same
            # finding, so both stay and the disagreement is recorded for the
            # auditor instead of one classification vanishing (F129).
            for other in a_by_identity[key]:
                classified.append({
                    "a": str(other.get("id")), "b": str(f.get("id")),
                    "a_severity": str(other.get("severity") or ""),
                    "b_severity": str(f.get("severity") or ""),
                    "a_category": other.get("category"),
                    "b_category": f.get("category")})
        seen.add(str(f.get("id")))
        b_kept.append(f)
    coverage, conflicts = [], []
    have = set()
    for src in (a_json.get("coverage") or [], b_json.get("coverage") or []):
        for row in src:
            if not isinstance(row, dict):
                continue
            check = normalise_check_id(row.get("check"))
            if check in have:
                conflicts.append(check)
                # Part A may mark a check "out of scope -- session B" because B
                # owns it (the split prompt invites that row). Keeping A's row
                # verbatim would then hide B's actual examination of the check.
                idx = next((i for i, r in enumerate(coverage)
                            if normalise_check_id(r.get("check")) == check), None)
                if idx is not None:
                    old_disp = str(coverage[idx].get("disposition") or "")
                    new_disp = str(row.get("disposition") or "")
                    # Every accepted spelling (`out of scope`, `out-of-scope`,
                    # and the bare detail-carried form) is one disposition.
                    if (_coverage_is_out_of_scope(old_disp)
                            and not _coverage_is_out_of_scope(new_disp)):
                        coverage[idx] = row
                continue
            have.add(check)
            coverage.append(row)
    artifacts = dict(a_json.get("artifacts") or {})
    artifacts.update({k: v for k, v in (b_json.get("artifacts") or {}).items()
                      if k not in artifacts})
    merged = {"submission_dir": a_json.get("submission_dir") or b_json.get("submission_dir"),
              "guidelines_source": (a_json.get("guidelines_source")
                                    or b_json.get("guidelines_source")),
              "findings": a_items + b_kept, "artifacts": artifacts,
              "coverage": coverage,
              "split_review": {"mode": review_split_of(ctx),
                               "sessions": [rid_guided_review(r), rid_guided_review_b(r)],
                               "from_a": len(a_items), "from_b": len(b_kept),
                               "deduped_b": deduped,
                               "classification_conflicts": classified,
                               "id_remap": remap, "coverage_conflicts": sorted(set(conflicts))}}
    # The discovery round's findings travel with the frozen list too. Each part
    # numbers its own discovery rows from X-001, so a collision has to be
    # namespaced exactly like the F-* ids above: two distinct observations under
    # one X id cannot be addressed independently downstream.
    a_extra, b_extra = [], []
    coverage_a, coverage_b = [], []
    for sb, findings_out, coverage_out in (
            (a_sb, a_extra, coverage_a), (b_sb, b_extra, coverage_b)):
        doc = read_json(sb / GUIDED_REVIEW_DIR / "round2" / "findings_extra.json",
                        revive=False, lenient=True) or {}
        findings_out += [dict(f) for f in (doc.get("findings") or []) if isinstance(f, dict)]
        coverage_out += [row for row in (doc.get("coverage") or []) if isinstance(row, dict)]
    used_x = {str(f.get("id")) for f in a_extra + b_extra if str(f.get("id") or "")}
    x_remap = {}
    for f in b_extra:
        fid = str(f.get("id") or "")
        if fid and fid in {str(x.get("id")) for x in a_extra}:
            n = 1
            while True:
                cand = f"X-{n:03d}" if n < 1000 else f"X-{n}"
                if not (900 <= n <= 999) and cand not in used_x:
                    break
                n += 1
            x_remap[fid] = cand
            f["id"] = cand
            # Typed id-bearing fields (never prose): a `check` cell that names
            # another finding is a reference and must follow the rename.
            if str(f.get("check") or "") == fid:
                f["check"] = cand
            used_x.add(cand)

    # Only the typed `id` field is remapped. Evidence, locations and the
    # manuscript's own identifiers may legitimately contain an X-NNN-looking
    # token (a sample id, a filename); rewriting those strings corrupts exactly
    # the evidence a read-only re-verification must re-open.
    extra = a_extra + b_extra
    for _row in coverage_b:
        if str(_row.get("check") or "") in x_remap:
            _row["check"] = x_remap[str(_row["check"])]
    if extra or coverage_a or coverage_b:
        # Keep each side's D4 coverage list even when both sides are clean: an
        # empty findings list is a legal clean run, and part A's coverage must
        # not disappear just because there were no findings to merge.
        coverage = []
        for row in coverage_a + coverage_b:
            if row not in coverage:
                coverage.append(row)
        write_json_atomic(b_sb / GUIDED_REVIEW_DIR / "round2" / "findings_extra.json",
                          {"findings": extra, "coverage": coverage})
    merged["split_review"]["x_id_remap"] = x_remap
    write_json_atomic(b_sb / GUIDED_REVIEW_DIR / "findings.json", merged)
    return merged["split_review"]


def postcheck_integrate(ctx: Ctx, rec: dict):
    """The integration arm's contract: self/ reworked with the WHOLE pool.

    One run per pool member. It is checked like the other content-producing
    stages, and it additionally has to show that it looked at EVERY donor: the
    ledger must exist, and the donor directories must be exactly the pool minus
    the run's own member (checked by the input-freshness layer).
    """
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "integrate", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    out = sb / INTEGRATED_DIR
    ff = _format_fix_stage_package(ctx, rec, out, warns, errs)
    if (ff or {}).get("skipped") == "symlinked package root":
        return False, errs, warns, None
    if not (out.is_dir() and any(out.iterdir())):
        errs.append(f"{INTEGRATED_DIR}/ is missing or empty (the integrated package is this "
                    f"stage's deliverable)")
    if not (sb / INTEGRATION_LEDGER_REL).is_file():
        errs.append(f"{INTEGRATION_LEDGER_REL} is missing: it is this stage's ledger (one row per "
                    f"ported or deliberately skipped difference, with the hierarchy-based "
                    f"justification, covering EVERY donor)")
    if not (sb / "others").is_dir():
        errs.append("others/ is missing: this run consumes the WHOLE candidate pool")
    elif not any(p.is_dir() for p in (sb / "others").iterdir()):
        warns.append("others/ contains no donor directory; the integration had nothing to "
                     "incorporate from")
    if not (out / "revision_report.json").is_file():
        warns.append(f"{INTEGRATED_DIR}/revision_report.json not found (the revision skill's "
                     f"machine-readable ledger; the integration stage's own ledger is "
                     f"{INTEGRATION_LEDGER_REL})")
    # M30 (source-hierarchy reconciliation): the same ledger the revise arm is
    # gated on is seeded into THIS sandbox and the stage prompt orders every row
    # disposed, but only `postcheck_revise` read it -- a rewrite/integration
    # could leave every seeded row untouched and pass (F04). The round's frozen
    # list is read from the run root because this sandbox carries no
    # guided_review/ copy.
    _m30_errs, _m30_warns = m30_hierarchy_problems(
        sb, round_consumed_findings(ctx, rec.get("round")), pkg=INTEGRATED_DIR)
    errs.extend(_m30_errs)
    warns.extend(_m30_warns)
    # Every donor must be visible in the ledger: a donor the agent never looked
    # at is the failure mode this stage exists to prevent, and the ledger row is
    # the evidence that it was read. Reported as a warning (the ledger is prose,
    # so a donor may legitimately be named differently in it), never a hard fail.
    donors = list(rec.get("other_ids") or [])
    ledger = sb / INTEGRATION_LEDGER_REL
    if donors and ledger.is_symlink():
        warns.append(f"{INTEGRATION_LEDGER_REL} is a symlink; it is not read as the ledger")
    elif donors and ledger.is_file():
        # The integration ledger is an agent-written prose deliverable; a
        # multi-GiB file must fail cheaply, not OOM the postcheck (F59).
        text = read_text_bounded(ledger)
        if text is None:
            text = ""
            warns.append(f"{INTEGRATION_LEDGER_REL} could not be read (it is a symlink/"
                         f"non-regular file or over the byte budget)")
        missing = [d for d in donors if not _finding_id_mentioned(str(d), text)]
        if missing:
            warns.append(f"{INTEGRATION_LEDGER_REL} does not mention donor(s) {missing}; every "
                         f"donor of the pool must appear in the ledger (a donor with nothing to "
                         f"port gets an explicit no-difference row) so the whole pool is provably "
                         f"accounted for")
    # Contract: the round's frozen discovery list is reconciled BY ID in the
    # ledger -- a resolution the revise arm made must not vanish in the merge.
    # Hard under the default strict policy (the ledger is machine-parsable
    # bookkeeping and the rows are mechanical), a warning otherwise.
    if rec.get("discovery_ids"):
        msgs = discovery_ledger_reconciliation_problems(ledger, rec.get("discovery_ids"))
        (errs if strict_dispositions(ctx) else warns).extend(msgs)
    summ = rec.get("summary") or {}
    for key in ("critical_remaining", "writing_remaining", "manual_items"):
        if not is_int(summ.get(key)):
            warns.append(f"marker summary.{key} is missing/not an integer "
                         f"(the report needs it; the ranking uses statistics first)")
        elif int(summ[key]) < 0:
            warns.append(f"marker summary.{key}={summ[key]} is NEGATIVE; a count of open "
                         f"findings or manual items cannot be negative, so the value is ignored "
                         f"for the ranking (treated like a missing number) -- check the agent's "
                         f"final report")
    tiebreak_selfreport_warnings(ctx, rec, summ, warns)
    if is_int(summ.get("donors_read")) and donors and int(summ["donors_read"]) != len(donors):
        warns.append(f"marker summary.donors_read={summ['donors_read']} but this run has "
                     f"{len(donors)} donor(s); the marker's audit number does not match the pool")
    # Same recovery as the revise stage, measured against this run's SELF copy.
    rec["backfill"] = backfill_missing_files(ctx, rec, [(sb / "self", "", ())], warns)
    errs.extend(f"document recovery failed: {e}" for e in rec["backfill"]["unresolved"])
    restrip_after_backfill(ctx, rec, out, warns)
    _edit_ins, _edit_del = content_edit_policy_allowed(ctx, rec)
    _edit_prefer = prefer_rewrite_allowed(ctx, rec)
    _edit_removable = soft_deletions_allowed(ctx, rec)
    _edit_retention = match_rewrites_by_content_retention_allowed(ctx, rec)
    errs.extend(content_edit_problems(ctx, sb / "self", out, "integrate",
                                      exempt_removed=pipeline_removed_sentences(
                                          rec, with_document=True),
                                      insertions_allowed=_edit_ins,
                                      deletions_allowed=_edit_del,
                                      prefer_rewrite=_edit_prefer,
                                      soft_deletions=_edit_removable,
                                      content_retention_flag=_edit_retention))
    if fact_survival_required(_edit_ins, _edit_del):
        errs.extend(fact_preservation_problems(
            sb / "self", out, "integrate",
            exempt_removed=pipeline_removed_sentences(rec, with_document=True)))
    errs.extend(identity_typo_problems(out, "integrate"))
    rec["raw_data"] = verify_readonly_raw_data(ctx, out, warns)
    errs.extend(rec["raw_data"].get("legacy_input_areas") or [])
    errs.extend(rec["raw_data"].get("readonly_failures") or [])
    _record_revision_token(rec, out, warns, errs=errs)
    _caption_and_document_checks(ctx, rec, freshness_vid(rec), [(sb / "self", "", ())],
                                 errs, warns)
    if word_docs_present([out]):
        check_visual_artifact(out / "VISUAL_CHECK.md",
                              f"the visual-inspection record {VISUAL_ARTIFACT_INTEGRATED}",
                              errs, warns, sandbox=sb, render_roots=[out])
    residual = placeholder_residual_report(ctx, sb, [(out, "", CORPUS_EXCLUDE_TOP)],
                                           "integrate", enforce=True, errs=errs, warns=warns)
    prov = number_provenance_report(sb, [(out, "", CORPUS_EXCLUDE_TOP)])
    residual.update({"unsourced_numbers_in_abstract_legends": prov.get("unsourced", 0),
                     "proved_numbers": prov.get("proved", 0),
                     "unsourced_examples": prov.get("examples", [])})
    rec["residual"] = residual
    if prov.get("unsourced"):
        warns.append(f"{prov['unsourced']} number(s) in the abstract/legends are not proved by "
                     f"any shipped data table -- see work/NUMBERS_LEDGER.md (the integration "
                     f"stage ports the donors' fixes; a number it changed follows the source "
                     f"hierarchy)")
    # W-11: the difference ledger's per-difference artifacts, its finding-effect
    # column, and the requirement that BOTH size classes appear when the pool
    # carries both rewrite levels. Plus W-12's language pass and the
    # "no NEW finding-tier family" comparison against this run's own base.
    levels = rewrite_pool_levels(ctx, int(rec["round"]))
    led = integration_ledger_report(out, list(rec.get("other_ids") or []),
                                    expect_both_levels=len([k for k in levels if k]) >= 2)
    rec["diff_ledger"] = led
    strict = strict_dispositions(ctx)
    if led["rows"]:
        if led["donors_absent"]:
            warns.append(f"integrate: DIFF_LEDGER.md does not name donor(s) "
                         f"{', '.join(led['donors_absent'][:4])} in its `donor` column")
        if led["expect_both_levels"] and not led["both_levels"]:
            warns.append(f"integrate: the pool contains both rewrite levels (structural and "
                         f"sentence-level) but DIFF_LEDGER.md has only the size class(es) "
                         f"{sorted(led['sizes'])} -- the ledger must weigh large and small "
                         f"differences")
        if led["missing_artifact"]:
            msg = (f"integrate: {len(led['missing_artifact'])} ledger row(s) carry no `artifact` "
                   f"(a before/after pair for a small row, an outline diff for a large row) -- "
                   f"the row cannot be re-checked")
            (errs if strict else warns).append(msg)
        if led["missing_finding"]:
            warns.append(f"integrate: {len(led['missing_finding'])} ledger row(s) do not state "
                         f"their `finding effect` (preserves/undoes <id> or none)")
        if led["missing_verdict"]:
            errs.append(f"integrate: {len(led['missing_verdict'])} ledger row(s) carry no "
                        f"`verdict` (port / keep-self / synthesize / ignore-cosmetic) -- the "
                        f"verdict is what classifies a row as an edit, so without it Rule 1B's "
                        f"`revalidated: confirmed` requirement cannot be enforced")
        if led["invalid_verdict"]:
            errs.append(f"integrate: {len(led['invalid_verdict'])} ledger row(s) carry a "
                        f"`verdict` outside port / keep-self / synthesize / ignore-cosmetic -- "
                        f"an unclassified row is not a disposed difference and the port gate "
                        f"cannot see it: " + "; ".join(led["invalid_verdict"][:4]))
        if led["invalid_size"]:
            errs.append(f"integrate: {len(led['invalid_size'])} ledger row(s) carry a `size` "
                        f"outside small / large -- the size-class requirement cannot be read: "
                        + "; ".join(led["invalid_size"][:4]))
        if led["legacy_ports"]:
            errs.append("integrate: DIFF_LEDGER.md has no `revalidated` column but carries "
                        "port/synthesize row(s) -- Rule 1B forbids editing an unverified item, "
                        "so a legacy ledger cannot legitimize a port; record the column and the "
                        "confirmed/rejected verdict")
        elif led["legacy_no_revalidated"]:
            warns.append("integrate: legacy DIFF_LEDGER.md has no `revalidated` column; "
                         "new runs must record one (this legacy ledger is not treated as a port)")
        elif led["missing_revalidated"]:
            errs.append(f"integrate: {len(led['missing_revalidated'])} ledger row(s) carry no "
                        f"`revalidated` verdict (Rule 1B requires confirmed/rejected per item)")
        if led["invalid_revalidated"]:
            errs.append(f"integrate: {len(led['invalid_revalidated'])} ledger row(s) carry a "
                        f"`revalidated` value other than confirmed/rejected -- Rule 1B records "
                        f"one verdict per item: " + "; ".join(led["invalid_revalidated"][:4]))
        if led["invalid_ports"]:
            errs.append(f"integrate: {len(led['invalid_ports'])} port/synthesize row(s) lack "
                        f"`revalidated: confirmed` -- Rule 1B forbids editing an unverified "
                        f"item: " + "; ".join(led["invalid_ports"][:4]))
        for undo in led["undoes"][:4]:
            warns.append(f"integrate: a ported difference would UNDO a resolved finding "
                         f"({undo}) -- keep the self wording unless the author decided otherwise")
    elif (out / "DIFF_LEDGER.md").is_file():
        # A header-only (or table-less) ledger satisfies every column check by
        # vacuity, so it must be a failure, not a warning: the difference ledger
        # is the only record that the donor set was read and disposed of. An
        # ABSENT file keeps the missing-deliverable path instead (variant B: a
        # repair completes bookkeeping, it never authors a deliverable), so this
        # extra error does not mask the "NO repair" decision.
        (errs if donors else warns).append(
            "integrate: DIFF_LEDGER.md carries no ledger row (a header-only or unparseable "
            "table cannot account for any difference; every donor needs at least its "
            "no-difference row)")
    else:
        warns.append("integrate: DIFF_LEDGER.md could not be parsed as a table (the per-difference "
                     "artifacts, the size classes and the finding-effect column cannot be checked)")
    add_stage_quality_checks(ctx, rec, [(sb / "self", "", ())],
                             [(out, "", CORPUS_EXCLUDE_TOP)],
                             out, "integrate", errs, warns)
    _check_pristine_copy(ctx, rec, pristine_dirname(ctx.sandbox_of(rec)), errs)
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def postcheck_rewrite(ctx: Ctx, rec: dict):
    """The rewrite arm's contract.

    The rewritten candidate is a FULL candidate (same documents, same content,
    alternative organization), so it is checked like the other content-producing
    stages: completion marker with stage="rewrite", a readable package in
    rewritten/, the document set preserved (with the same recovery layer), a
    recorded visual pass, and a REQUIRED rewritten/REWRITE_REPORT.md -- the
    stage's ledger, whose "PROBLEMS SURFACED" section is the feedback/reference
    deliverable later stages and the author receive. The report is prose, so it
    is required to EXIST (a missing report is a failed attempt); its content is
    never parsed for scores.
    """
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "rewrite", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    out = sb / REWRITTEN_DIR
    ff = _format_fix_stage_package(ctx, rec, out, warns, errs)
    if (ff or {}).get("skipped") == "symlinked package root":
        return False, errs, warns, None
    if not (out.is_dir() and any(out.iterdir())):
        errs.append(f"{REWRITTEN_DIR}/ is missing or empty (the full rewritten candidate is this "
                    f"stage's deliverable; a non-empty {REWRITTEN_DIR}/ is required, though it is "
                    f"not by itself a completion signal)")
    if not (sb / REWRITE_REPORT_REL).is_file():
        errs.append(f"{REWRITE_REPORT_REL} is missing: it is this stage's ledger (the organization "
                    f"map, what was deliberately left unchanged, and the problems the rewrite "
                    f"surfaced -- the feedback/reference deliverable for later stages and the "
                    f"author)")
    elif not (sb / REWRITE_REPORT_REL).stat().st_size:
        errs.append(f"{REWRITE_REPORT_REL} is EMPTY (structured output): write the organization "
                    f"map, the deliberately-unchanged list and the problems the rewrite surfaced")
    # The mode's own manual-list file (readme by default), not always
    # MANUAL_STEPS.md (F21).
    _manual_rel = handoff_target(author_to_complete_mode_of(ctx))
    _m_out = count_manual_steps(out / _manual_rel)
    _m_sb = count_manual_steps(sb / _manual_rel)
    if _m_out == MANUAL_STEPS_UNREADABLE or _m_sb == MANUAL_STEPS_UNREADABLE:
        warns.append(f"{_manual_rel} exists but could not be read (unreadable, oversized or "
                     f"a symlink); its manual-item count is UNKNOWN, not 0")
    if _m_out is None and _m_sb is None:
        if not _zero_item_handoff_package(author_to_complete_mode_of(ctx), marker):
            warns.append(f"{_manual_rel} not found under {REWRITTEN_DIR}/ (the decision report "
                         f"will show the manual-item count as unknown; the count is reported only "
                         f"and never ranked)")
    # M30: seeded into this sandbox and ordered by the stage prompt, but only the
    # revise postcheck gated it (F04). The round's frozen list lives in the run
    # root; this sandbox carries no guided_review/ copy.
    _m30_errs, _m30_warns = m30_hierarchy_problems(
        sb, round_consumed_findings(ctx, rec.get("round")), pkg=REWRITTEN_DIR)
    errs.extend(_m30_errs)
    warns.extend(_m30_warns)
    summ = rec.get("summary") or {}
    for key in ("critical_remaining", "writing_remaining", "manual_items"):
        if not is_int(summ.get(key)):
            warns.append(f"marker summary.{key} is missing/not an integer "
                         f"(the report needs it; the ranking uses statistics first)")
        elif int(summ[key]) < 0:
            warns.append(f"marker summary.{key}={summ[key]} is NEGATIVE; a count of open "
                         f"findings or manual items cannot be negative, so the value is ignored "
                         f"for the ranking (treated like a missing number) -- check the agent's "
                         f"final report")
    tiebreak_selfreport_warnings(ctx, rec, summ, warns)
    for key in ("reorganized_sections", "problems_surfaced"):
        if not is_int(summ.get(key)):
            warns.append(f"marker summary.{key} is missing/not an integer (reported only; it "
                         f"documents how much the rewrite reorganized and what it surfaced)")
    # The rewrite must not lose base content: same recovery as revise/integration.
    rec["backfill"] = backfill_missing_files(ctx, rec, [(sb / "base", "", ())], warns)
    errs.extend(f"document recovery failed: {e}" for e in rec["backfill"]["unresolved"])
    restrip_after_backfill(ctx, rec, sb / REWRITTEN_DIR, warns)
    _edit_ins, _edit_del = content_edit_policy_allowed(ctx, rec)
    _edit_prefer = prefer_rewrite_allowed(ctx, rec)
    _edit_removable = soft_deletions_allowed(ctx, rec)
    _edit_retention = match_rewrites_by_content_retention_allowed(ctx, rec)
    errs.extend(content_edit_problems(ctx, sb / "base", sb / REWRITTEN_DIR, "rewrite",
                                      exempt_removed=pipeline_removed_sentences(
                                          rec, with_document=True),
                                      insertions_allowed=_edit_ins,
                                      deletions_allowed=_edit_del,
                                      prefer_rewrite=_edit_prefer,
                                      soft_deletions=_edit_removable,
                                      content_retention_flag=_edit_retention))
    if fact_survival_required(_edit_ins, _edit_del):
        errs.extend(fact_preservation_problems(
            sb / "base", sb / REWRITTEN_DIR, "rewrite",
            exempt_removed=pipeline_removed_sentences(rec, with_document=True)))
    errs.extend(identity_typo_problems(sb / REWRITTEN_DIR, "rewrite"))
    rec["raw_data"] = verify_readonly_raw_data(ctx, sb / REWRITTEN_DIR, warns)
    errs.extend(rec["raw_data"].get("legacy_input_areas") or [])
    errs.extend(rec["raw_data"].get("readonly_failures") or [])
    _record_revision_token(rec, sb / REWRITTEN_DIR, warns, errs=errs)
    _caption_and_document_checks(ctx, rec, freshness_vid(rec) or A1_ID,
                                 [(sb / "base", "", ())], errs, warns)
    if word_docs_present([out]):
        check_visual_artifact(out / "VISUAL_CHECK.md",
                              f"the visual-inspection record {VISUAL_ARTIFACT_REWRITTEN}",
                              errs, warns, sandbox=sb, render_roots=[out])
    rec["residual"] = placeholder_residual_report(ctx, sb, [(out, "", CORPUS_EXCLUDE_TOP)],
                                                  "rewrite", enforce=True, errs=errs, warns=warns)
    # W-11/W-12: the arm's declared LEVEL, the language pass, and the
    # "no NEW finding-tier family" comparison against the arm's own base.
    level = str(rec.get("rewrite_level") or "")
    rep = out / "REWRITE_REPORT.md"
    if level and rep.is_file():
        _rep = read_text_bounded(rep)
        declared = (re.search(r"(?im)^\s*(?:[-*]\s*)?LEVEL\s*[:=]\s*(structural|sentence)\b",
                              _rep[:4000]) if _rep else None)
        if declared is None:
            warns.append(f"rewrite: REWRITE_REPORT.md does not state the arm's level "
                         f"({level!r}); the integration stage weighs large and small differences "
                         f"from that declaration")
        elif declared.group(1).lower() != level:
            errs.append(f"rewrite: REWRITE_REPORT.md declares level "
                        f"{declared.group(1).lower()!r} but this arm is {level!r} -- the round "
                        f"stages one structural and one sentence-level arm so the pool has both "
                        f"kinds of difference")
    add_stage_quality_checks(ctx, rec, [(sb / "base", "", ())],
                             [(out, "", CORPUS_EXCLUDE_TOP)],
                             out, "rewrite", errs, warns)
    _check_pristine_copy(ctx, rec, pristine_dirname(ctx.sandbox_of(rec)), errs)
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def _norm_opponent_label(x) -> str:
    """Case/whitespace-insensitive opponent label ('V1 ', 'v1' -> 'v1').

    Labels are issued as v1..vK by the orchestrator, but they are typed back
    by an LLM: 'V1' or 'v1 ' is the same opponent and must not cost the panel
    a comparison (a sheet that omits an issued label FAILS the run, so a
    case slip would otherwise shrink the panel and stall the round).
    """
    return str(x or "").strip().lower()


def _norm_basis_item(item):
    """(tier, severity, evidence) of one ledger item, or None when malformed."""
    if not isinstance(item, dict):
        return None
    tier = str(item.get("tier") or "").strip().lower()
    severity = str(item.get("severity") or "").strip().lower()
    evidence = str(item.get("evidence") or "").strip()
    if tier not in BASIS_TIERS or severity not in SEVERITIES or not evidence:
        return None
    return tier, severity, evidence


def _basis_row_key(side, tier, severity, evidence, check) -> tuple:
    """One ledger item's identity for duplicate detection.

    A defect INSTANCE is (side, tier, severity, check, normalized evidence). Two
    copies of the same row identified this way are one item: counting them twice
    doubled a comparison's arithmetic before the cross-sheet census could dedup
    anything (the census only runs after the per-comparison score is derived).
    """
    return (str(side), str(tier), str(severity), str(check or ""),
            " ".join(str(evidence or "").split()).lower())


def ledger_items(comp: dict):
    """[(side, tier, severity, evidence, check_id, ai_suspicion)] for a comparison.

    ONE normalizer for the derivation and the validator: `None` when the sheet
    is malformed (so the caller can report it), otherwise every row carries the
    side it was filed on, its normalized tier and severity, the evidence, the
    frozen check id it cites (FMT-*/Q1-Q12 mapped onto their owners, "" when the
    cell is absent) and whether it is a speculative-AI row (`J4` + "possible AI").

    An EXACT duplicate row (same side, tier, severity, CANONICAL check and
    evidence) is one defect instance and is emitted once. `judge_basis_problems`
    reports the duplicate as a contract problem; the derivation must not count
    it twice.
    """
    if not isinstance(comp, dict):
        return None
    out, seen = [], set()
    for side in ("resolved", "introduced"):
        raw = comp.get(side)
        if not isinstance(raw, list):
            return None
        for item in raw:
            norm = _norm_basis_item(item)
            if norm is None:
                return None
            cid = _norm_check_id(item.get("check")) if isinstance(item, dict) else ""
            # The key uses the FROZEN spelling, exactly like the validator in
            # `judge_basis_problems`: the documented padded spelling `M01` and
            # the frozen `M1` name ONE check, so they name one defect instance.
            key = _basis_row_key(side, norm[0], norm[1], norm[2], _frozen_check_id(cid))
            if key in seen:
                continue
            seen.add(key)
            out.append((side, norm[0], norm[1], norm[2], cid,
                        bool(cid == "J4"
                             and norm[2].strip().lower().startswith("possible ai"))))
    return out


def tier_net_scores(items) -> dict:
    """{tier: capped net} -- resolved rows add, introduced rows subtract (per tier).

    The M18/M19 length contribution is capped at +-1: both are formatting-tier
    MINOR rows, and the judge prompt promises length "may move a comparison by at
    most one point". The cap applies to the length rows' aggregate, so a length
    row plus another formatting row still counts normally.
    """
    raw = {tier: 0 for tier in BASIS_TIERS}
    length_net = 0
    for side, tier, severity, _e, cid, _ai in items:
        weight = TIER_ROW_WEIGHTS.get(tier, {}).get(severity, 0)
        signed = weight if side == "resolved" else -weight
        if tier == "formatting" and _is_length_guard_check(cid):
            length_net += signed
        else:
            raw[tier] = raw.get(tier, 0) + signed
    raw["formatting"] += max(-1, min(1, length_net))
    return {tier: max(-TIER_CAPS.get(tier, 0), min(TIER_CAPS.get(tier, 0), net))
            for tier, net in raw.items()}


# --- the issue census (the selection's LEADING ranking input) ---------------
# The judge ledger is the only place in the pipeline where an issue carries a
# TIER: a comparison's `resolved` rows name the OPPONENT's defects and its
# `introduced` rows name the TARGET's. The panel therefore already measures
# "how many issues of each tier does this version carry" -- it just never
# counted them. The census counts them in CODE, from the sheets the panel
# produced:
#   * `own`  rows a version's OWN sessions attribute to it (the sessions that
#            swept it as their target: their `introduced` rows);
#   * `peer` rows the OTHER versions' sessions attribute to it (a session whose
#            target is W lists V's defects in the (W vs V) comparison's
#            `resolved` rows);
#   * rows are DEDUPLICATED per (session, version, tier, severity, check,
#     normalized evidence): the same defect a judge repeats in every opponent
#     comparison of one session is ONE issue, never |field|-1 of them. NO
#     cross-sheet matching is performed by default (`dedup_mode` "off"): a row
#     two sessions both filed counts twice. The OPT-IN "location" mode merges
#     rows across sheets only on a structured key (defect class + exact line +
#     fuzzy-matchable >= 7-word excerpt); see DEDUP_MODES below.
# The own/peer split is deliberate: the two sources have different scrutiny
# depth (own = an artifact-backed sweep of the version, peer = a read-only
# comparison against it), so a large own/peer gap is the visible symptom of a
# panel that under-reads its opponents. The count is reported per tier AND per
# severity, and normalized by the number of sessions that could have mentioned
# the version (`per_session`), which is stable as the field size changes --
# that is the number a chain of runs can compare.


def _issue_row_key(tier, severity, evidence, check) -> tuple:
    """One ledger row's identity inside a (session, version) bucket."""
    return (str(tier), str(severity), str(check or ""),
            " ".join(str(evidence or "").split()).lower())

# ---- the OPT-IN structured-location dedup (default OFF) --------------------
# Cross-sheet matching by free-text evidence was removed because it is a noise
# source. This optional mode instead matches on a STRUCTURED key the judge rows
# already carry in prose: the defect CLASS -- the NORMALIZED CHECK ID the sheet
# cites, whatever it is (the numeric `M`-ids are examples, never a closed set:
# `J1`-`J5`, `FMT-*` -> `M20`, the writing-rubric `Q` ids -> `J3`, and any other
# id is its own class) --, an exact LINE number, and the excerpt (at least
# DEDUP_MIN_WORDS words) matched
# FUZZILY (token-set Jaccard >= DEDUP_FUZZY_THRESHOLD). Rows without a parseable
# line number, or with a shorter excerpt, are NEVER merged (the conservative
# direction). It is enabled only by `setup --dedup-mode location` /
# `set-dedup-mode location`; the default `off` performs no cross-sheet merging.
DEDUP_MODES = ("off", "location")
DEDUP_MIN_WORDS = 7
DEDUP_FUZZY_THRESHOLD = 0.8
DEDUP_LINE_RE = re.compile(r"(?:\blines?\b|\bln\b|\bl\.)\s*[:#]?\s*(\d+)\b", re.I)
DEDUP_WORD_RE = re.compile(r"[0-9A-Za-z]+")
# The document the excerpt was taken from. A line number alone is ambiguous
# between two files; without this a repeated sentence at the same line in two
# documents merged as one defect (F-009).
DEDUP_DOC_RE = re.compile(
    r"([\w][\w./-]*\.(?:md|markdown|txt|tex|ltx|docx|doc|rtf|pdf|csv|tsv|json|py|bib))"
    r"(?::\d+|\b)", re.I)
_NUMERIC_CHECK_RE = re.compile(r"^M0*(\d+)$", re.I)
# The FROZEN vocabulary also contains J ids, and the review contract's
# norm() maps `J05` to `J5`; the judge-side mapping must do the same (F069).
_FROZEN_NUMERIC_CHECK_RE = re.compile(r"^([MJ])0*(\d+)$", re.I)


def dedup_mode_of(ctx=None) -> str:
    """The configured dedup mode ('off' when unset/unknown; an operator typo dies)."""
    raw = (getattr(ctx, "cfg", None) or {}).get("dedup_mode")
    mode = str(raw or "off").strip().lower()
    if mode not in DEDUP_MODES:
        die(f"pipeline_config.json records dedup_mode {mode!r}, which is not one of "
            f"{', '.join(DEDUP_MODES)}. Fix it with `set-dedup-mode <mode>` or start a fresh "
            f"root.")
    return mode


def dedup_class_id(check) -> str:
    """The defect CLASS used by the dedup key: the NORMALIZED check id.

    `M01`, `M02`, ... are examples (zero-padded numeric check ids), never a
    closed set: `J1`-`J5` are their own classes, `FMT-*` normalizes to `M20`,
    the writing-rubric `Q` ids to `J3`, and any other id the sheet cites is its
    own class. A row with NO check id has no class and never merges.
    """
    cid = _norm_check_id(check)
    m = _FROZEN_NUMERIC_CHECK_RE.match(cid)
    if m:
        # M ids stay zero-padded (the dedup ledger's documented spelling);
        # J ids normalize to the frozen vocabulary's unpadded form so J05 and
        # J5 are ONE class (F093).
        n = int(m.group(2))
        return f"M{n:02d}" if m.group(1).upper() == "M" else f"J{n}"
    return cid


def dedup_location_of(evidence) -> tuple:
    """(line or None, word tuple, document or None) parsed from one row."""
    text = " ".join(str(evidence or "").split())
    m = DEDUP_LINE_RE.search(text)
    line = int(m.group(1)) if m else None
    d = DEDUP_DOC_RE.search(text)
    doc = d.group(1).replace("\\", "/").lower() if d else None
    # Tokenize the EXCERPT, not the whole cell: the location prefix alone
    # (a long path + line) met the minimum-word bar and merged distinct short
    # excerpts at the same line. Strip through the line locator and any quote
    # delimiters, then use the quoted text when the cell carries one.
    excerpt = text[m.end():] if m else text
    excerpt = re.sub(r"^\s*[:#\-\u2013\u2014|,.]+\s*", "", excerpt)
    q = None
    # Match each opening delimiter with ITS OWN closer. The old mixed class
    # closed a double-quoted excerpt at an internal apostrophe ("the patient's
    # dose"), leaving two words that could never meet DEDUP_MIN_WORDS (R03).
    # The straight/curly single quote is also the possessive apostrophe, so it
    # only delimits when it is not between word characters.
    for opener, closer, guard in (('"', '"', False), ("\u201c", "\u201d", False),
                                  ("\u2018", "\u2019", True), ("'", "'", True)):
        pat = ((r"(?<![\w])" if guard else "") + re.escape(opener)
               + r"(.+?)" + re.escape(closer) + (r"(?![\w])" if guard else ""))
        q = re.search(pat, excerpt)
        if q:
            break
    if q:
        excerpt = q.group(1)
    return line, tuple(w.lower() for w in DEDUP_WORD_RE.findall(excerpt)), doc


def dedup_fuzzy_similarity(a_words, b_words) -> float:
    """Token-SET Jaccard similarity (0.0 when either side is empty)."""
    a, b = set(a_words or ()), set(b_words or ())
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def dedup_rows_match(class_a, loc_a, class_b, loc_b, severity_a=None,
                     severity_b=None, threshold: float = None) -> bool:
    """True when two rows are the SAME defect under the structured key.

    Requires: same defect class, the SAME severity, BOTH line numbers present
    and EQUAL, both excerpts at least DEDUP_MIN_WORDS words, and token-set
    Jaccard >= threshold. When both rows name a document (a `file.ext:line`
    token in the evidence), the documents must be EQUAL: a line number alone is
    ambiguous between two documents. A row with NO check id has no defect class
    and never merges. A severity disagreement is an adjudication, never a merge
    whose winner depends on input order (F-009).
    """
    if not class_a or not class_b or class_a != class_b:
        return False
    if severity_a != severity_b:
        return False
    line_a, words_a, doc_a = loc_a
    line_b, words_b, doc_b = loc_b
    if line_a is None or line_b is None or line_a != line_b:
        return False
    if doc_a and doc_b and doc_a != doc_b:
        return False
    if len(words_a) < DEDUP_MIN_WORDS or len(words_b) < DEDUP_MIN_WORDS:
        return False
    thr = DEDUP_FUZZY_THRESHOLD if threshold is None else float(threshold)
    return dedup_fuzzy_similarity(words_a, words_b) >= thr


def dedup_same_place(loc_a, loc_b) -> bool:
    """True when two findings name the SAME location cell (lowercased, squeezed).

    The census key needs a literal `line N` on both sides; the finding format
    spells a location as a document/section/paragraph reference ("Results,
    paragraph 2") just as often. This is the fallback that keeps a same-place
    comparison possible without loosening `dedup_rows_match` itself.
    """
    a = " ".join(str(loc_a or "").lower().split())
    return bool(a) and a == " ".join(str(loc_b or "").lower().split())


def dedup_excerpts_match(loc_a: tuple, loc_b: tuple, threshold: float = None) -> bool:
    """Both excerpts carry DEDUP_MIN_WORDS and overlap at the census threshold."""
    _line_a, words_a = loc_a[0], loc_a[1]
    _line_b, words_b = loc_b[0], loc_b[1]
    if len(words_a) < DEDUP_MIN_WORDS or len(words_b) < DEDUP_MIN_WORDS:
        return False
    thr = DEDUP_FUZZY_THRESHOLD if threshold is None else float(threshold)
    return dedup_fuzzy_similarity(words_a, words_b) >= thr


# The judge-side instruction the OPT-IN `dedup_mode` "location" adds to the
# prompt (never concatenated in the default mode, so the historical prompt is
# byte-identical): the machine reader needs `line N` and a long enough quote to
# find the same defect across two sessions' sheets.
DEDUP_LOCATION_JUDGE_RULE = """
=== ISSUE-LOCATION RULE (this pipeline merges duplicate issue rows by location) ===

The issue census merges the rows TWO sessions file for the SAME defect, so every ledger row must be
machine-locatable from its `evidence` alone:

  * name the LINE NUMBER of the affected text as `line N` (e.g. `line 42 of the manuscript`), and
  * quote AT LEAST 7 words of the affected text after it (e.g. `line 42: the treated group showed
    a higher median than the control group`).

Two rows are merged only when their `check` resolves to the same defect class, their line numbers
are EQUAL, and their quoted excerpts overlap at the word-set level. Every frozen check id is its
own class (M01, M02, ... are examples of the numeric ids, not the whole set: J1-J5, FMT-* and the
writing-rubric ids all work), so cite the check you actually read. A row without a parseable
`line N` or with a shorter quote is never merged -- it is counted on its own. This rule only makes
the rows machine-locatable; it never changes what you report or how it is scored.
"""


def build_issue_census(observations, field_ids, sessions_expected=None,
                       dedup: str = "off", dedup_threshold: float = None) -> dict:
    """{vid: issue counts per tier/severity} from the round's judge sheets.

    `observations` is an iterable of `(session_id, target_vid, opponent_vid,
    comparison)` for every resolvable comparison the panel produced. A row is
    attributed to the version whose defect it names (`introduced` -> the
    target, `resolved` -> the opponent) and to the source that found it
    (`own` when that version is the session's target, else `peer`). Counts are
    the REPORTED statistic and the tie-break's input; they never change a score
    or a gate. `sessions_expected` is the number of enabled sessions that could
    have mentioned a version (the round's total); without it the rate falls back
    to the sessions that actually contributed.

    Cross-sheet dedup is OFF by default (`dedup="off"`): the counts are the
    mentions each sheet filed, collapsed only per (session, version) -- a judge
    sheet that repeats the same row for several opponent comparisons counts it
    once. The OPT-IN `dedup="location"` mode merges rows ACROSS sheets when the
    structured key matches: the same defect CLASS (the NORMALIZED CHECK ID --
    `M01`/`M02`/... are examples, never a closed set; `J1`-`J5`, `FMT-*` ->
    `M20`, the writing-rubric `Q` ids -> `J3`, and any other id is its own
    class), the SAME exact line number, and evidence excerpts of
    at least DEDUP_MIN_WORDS words whose token-set Jaccard is >=
    dedup_threshold (DEDUP_FUZZY_THRESHOLD when None). Rows without a parseable
    line number or with a shorter excerpt are never merged; every merge is
    recorded under the version's `dedup_audit` for inspection.

    Per (version, tier, severity): `own`/`peer`/`total` are the EFFECTIVE counts
    (deduplicated when the mode is on), `raw_own`/`raw_peer` the pre-dedup
    counts, and `merged_own`/`merged_peer` the number of rows merged away; the
    `peer_rate`/`own_rate` divide the effective counts by the OPPORTUNITIES.
    """
    field_ids = [str(v) for v in field_ids]
    mode = str(dedup or "off").strip().lower()
    if mode not in DEDUP_MODES:
        mode = "off"
    census = {vid: {"tiers": {t: {s: {"own": 0, "peer": 0, "raw_own": 0, "raw_peer": 0,
                                     "merged_own": 0, "merged_peer": 0}
                              for s in SEVERITIES} for t in BASIS_TIERS},
                    "own_sessions": set(), "peer_sessions": set(),
                    "own_opps": set(), "peer_opps": set(),
                    "dedup_audit": []} for vid in field_ids}
    seen = {}                       # (session, version) -> row keys already counted
    accepted = {}                   # (version, source) -> [(class, (line, words), session)]
    for sess, target, opp, comp in observations:
        if target in census:
            # OPPORTUNITIES are one per (session, opponent) COMPARISON, not per
            # distinct opponent: with two judges and two opponents a version can
            # carry four mentions over two opponent ids, and dividing by the ids
            # alone reported own_rate 2.0 (F004). `own_sessions`/`peer_sessions`
            # stay the session counts.
            census[target]["own_opps"].add((str(sess), str(opp)))
        if opp in census:
            census[opp]["peer_opps"].add((str(sess), str(target)))
        items = ledger_items(comp)
        if not items:
            continue
        target, opp = str(target), str(opp)
        for side, tier, severity, evidence, check, _ai in items:
            vid = target if side == "introduced" else opp
            c = census.get(vid)
            if c is None or tier not in c["tiers"] or severity not in SEVERITIES:
                continue
            bucket = seen.setdefault((sess, vid), set())
            key = _issue_row_key(tier, severity, evidence, check)
            if key in bucket:
                continue
            bucket.add(key)
            src = "own" if vid == target else "peer"
            c["tiers"][tier][severity]["raw_" + src] += 1
            (c["own_sessions"] if src == "own" else c["peer_sessions"]).add(sess)
            effective = True
            if mode == "location":
                class_id = dedup_class_id(check)
                loc = dedup_location_of(evidence)
                entries = accepted.setdefault((vid, src), [])
                for kept_class, kept_loc, kept_sess, kept_severity in entries:
                    if dedup_rows_match(class_id, loc, kept_class, kept_loc,
                                        severity, kept_severity,
                                        threshold=dedup_threshold):
                        effective = False
                        c["tiers"][tier][severity]["merged_" + src] += 1
                        c["dedup_audit"].append({
                            "version": vid, "source": src, "session": str(sess),
                            "class": class_id, "line": loc[0], "document": loc[2],
                            "severity": severity,
                            "excerpt": " ".join(str(evidence or "").split())[:200],
                            "kept_session": str(kept_sess),
                            "kept_severity": kept_severity,
                            "kept_excerpt": " ".join(kept_loc[1])[:200]})
                        break
                else:
                    entries.append((class_id, loc, sess, severity))
            if effective:
                c["tiers"][tier][severity][src] += 1
    n_expected = (int(sessions_expected) if is_int(sessions_expected) else None)
    out = {}
    for vid in field_ids:
        c = census[vid]
        sev_totals = {s: {"own": 0, "peer": 0, "total": 0, "raw_own": 0, "raw_peer": 0,
                          "merged_own": 0, "merged_peer": 0} for s in SEVERITIES}
        tiers, own_total, peer_total = {}, 0, 0
        raw_own_total = raw_peer_total = merged_own_total = merged_peer_total = 0
        for tier in BASIS_TIERS:
            per_sev, t_own, t_peer = {}, 0, 0
            for sev in SEVERITIES:
                d = c["tiers"][tier][sev]
                own, peer = d["own"], d["peer"]
                n_own_opps = len(c["own_opps"])
                n_peer_opps = len(c["peer_opps"])
                per_sev[sev] = {
                    "own": own, "peer": peer, "total": own + peer,
                    "raw_own": d["raw_own"], "raw_peer": d["raw_peer"],
                    "merged_own": d["merged_own"], "merged_peer": d["merged_peer"],
                    "peer_rate": (round(peer / n_peer_opps, 6) if n_peer_opps else 0.0),
                    "own_rate": (round(own / n_own_opps, 6) if n_own_opps else 0.0),
                }
                for k in ("own", "peer", "raw_own", "raw_peer", "merged_own", "merged_peer"):
                    sev_totals[sev][k] += d[k]
                sev_totals[sev]["total"] += own + peer
                t_own += own
                t_peer += peer
            total = t_own + t_peer
            tiers[tier] = {"own": t_own, "peer": t_peer, "total": total,
                           "severities": per_sev}
            own_total += t_own
            peer_total += t_peer
            raw_own_total += sum(per_sev[s]["raw_own"] for s in SEVERITIES)
            raw_peer_total += sum(per_sev[s]["raw_peer"] for s in SEVERITIES)
            merged_own_total += sum(per_sev[s]["merged_own"] for s in SEVERITIES)
            merged_peer_total += sum(per_sev[s]["merged_peer"] for s in SEVERITIES)
        total = own_total + peer_total
        raw_total = raw_own_total + raw_peer_total
        n_sessions = n_expected if n_expected is not None else (
            len(c["own_sessions"]) + len(c["peer_sessions"]))
        rate = (round(total / n_sessions, 4) if n_sessions else None)
        raw_rate = (round(raw_total / n_sessions, 4) if n_sessions else None)
        for row in tiers.values():
            row["per_session"] = (round(row["total"] / n_sessions, 4) if n_sessions else None)
            for per_sev in row["severities"].values():
                per_sev["per_session"] = (round(per_sev["total"] / n_sessions, 4)
                                          if n_sessions else None)
        merged_total = merged_own_total + merged_peer_total
        out[vid] = {"tiers": tiers,
                    "severities": {s: dict(v, per_session=(round(v["total"] / n_sessions, 4)
                                                           if n_sessions else None))
                                   for s, v in sev_totals.items()},
                    "own": own_total, "peer": peer_total, "total": total,
                    "raw_own": raw_own_total, "raw_peer": raw_peer_total,
                    "raw_total": raw_total,
                    "merged_own": merged_own_total, "merged_peer": merged_peer_total,
                    "merged": merged_total,
                    "dedup_mode": mode,
                    "dedup_audit": c["dedup_audit"],
                    "per_session": rate,
                    "raw_per_session": raw_rate,
                    "own_sessions": len(c["own_sessions"]),
                    "peer_sessions": len(c["peer_sessions"]),
                    "own_opps": len(c["own_opps"]),
                    "peer_opps": len(c["peer_opps"]),
                    "sessions_expected": n_sessions}
    return out


def build_issue_ledger_rows(observations, field_ids, dedup: str = "off",
                            dedup_threshold: float = None) -> list:
    """The LONG FORM of the issue census: one row per defect mention the panel filed.

    `observations` is the same iterable of `(session_id, target_vid, opponent_vid,
    comparison)` the census counts (`build_issue_census`); this function returns
    the rows themselves instead of the counts, with every field the census
    attributes by -- so `reports/round<r>_defects.csv` answers "WHICH defects
    does each version carry, and what does each one say" beside the census's
    "how many". Attribution follows the census EXACTLY:

      * the version a row is attributed to is the one whose defect it names --
        the TARGET for its `introduced` rows, the OPPONENT for the `resolved`
        rows of the comparison it was filed in;
      * `source` is `own` when that version was the session's sweep target and
        `peer` when it was the comparison's opponent;
      * a row repeated inside ONE session for the same version is kept ONCE (the
        per-(session, version, tier, severity, check, normalized evidence) key),
        and with the OPT-IN `dedup="location"` mode a row matching an earlier
        accepted row (same defect class, same line number, >= 7-word excerpt with
        token-set Jaccard >= threshold) is kept but marked `counted: false`, so
        the file lists every mention while the `counted` column still adds up to
        the census (`counted="yes"` rows == the census's `total`).

    The rows come out in reading order (session, then the order the sheet filed
    them) and carry the meta an operator asks about per defect: the target and
    peer version, the section of the sheet (`side`), the frozen check id, the
    defect class (`tier`), the severity rung, and the sheet's own evidence
    sentence as the verbal description.
    """
    field_ids = [str(v) for v in field_ids]
    mode = str(dedup or "off").strip().lower()
    if mode not in DEDUP_MODES:
        mode = "off"
    known = set(field_ids)
    seen, accepted = {}, {}
    rows = []
    for sess, target, opp, comp in observations:
        items = ledger_items(comp)
        if not items:
            continue
        target, opp = str(target), str(opp)
        for side, tier, severity, evidence, check, _ai in items:
            vid = target if side == "introduced" else opp
            if vid not in known or tier not in BASIS_TIERS or severity not in SEVERITIES:
                continue
            bucket = seen.setdefault((sess, vid), set())
            key = _issue_row_key(tier, severity, evidence, check)
            if key in bucket:
                continue                    # the sheet repeats it in this session
            bucket.add(key)
            src = "own" if vid == target else "peer"
            counted, merged_into = True, ""
            if mode == "location":
                class_id = dedup_class_id(check)
                loc = dedup_location_of(evidence)
                entries = accepted.setdefault((vid, src), [])
                for kept_class, kept_loc, kept_sess, kept_severity in entries:
                    if dedup_rows_match(class_id, loc, kept_class, kept_loc,
                                        severity, kept_severity,
                                        threshold=dedup_threshold):
                        counted, merged_into = False, str(kept_sess)
                        break
                else:
                    entries.append((class_id, loc, sess, severity))
            rows.append({
                "session": str(sess), "target_version": target, "peer_version": opp,
                "version": vid, "source": src, "side": side, "check": check,
                "tier": tier, "severity": severity,
                "evidence": " ".join(str(evidence or "").split()),
                "comparison_score": comp.get("score"),
                "comparison_basis": (str(comp.get("basis")) if comp.get("basis") else ""),
                "dedup_mode": mode,
                "counted": "yes" if counted else "no",
                "merged_into": merged_into})
    return rows


def derived_comparison_basis(comp: dict):
    """The tier the lexicographic derivation decides on ("none" for a clean 0).

    For a non-zero score this is the FIRST tier whose net is not zero -- the tier
    that decides the comparison. For a net-zero sheet with rows it is the
    highest-priority tier in which the two versions differ at all, and for an
    empty (or all-zero) sheet it is "none".
    """
    items = ledger_items(comp)
    if items is None:
        return None
    nets = tier_net_scores(items)
    for tier in BASIS_TIERS:
        if nets[tier]:
            return tier
    for tier in BASIS_TIERS:
        if any(t == tier for _s, t, _sev, _e, _c, _ai in items):
            return tier
    return "none"


def derived_comparison_score(comp: dict):
    """The integer a comparison's ledger rows imply (judge contract v4).

    LEXICOGRAPHIC: the six tiers are compared IN THE FIXED PRIORITY ORDER
    correctness > preservation > completeness > consistency > writing >
    formatting. Within one tier, resolved rows add and introduced rows subtract
    (minor 1 / major 2 / critical 3 / fatal 4) and the net is capped at +-4. The
    FIRST tier whose net is not zero DECIDES the comparison: the sign is its
    sign, and the magnitude is its |net|, bounded by the rung its own deciding
    rows can back -- a run of MINOR rows reaches +-2, a tier with a MAJOR row
    reaches +-3, a tier with a CRITICAL or FATAL row reaches +-4. Every lower
    tier is then IGNORED: a consistency improvement can never offset a
    correctness loss, and a formatting improvement can never offset a
    completeness loss. A comparison whose six nets are all zero is 0.
    """
    items = ledger_items(comp)
    if items is None:
        return None
    nets = tier_net_scores(items)
    for tier in BASIS_TIERS:
        net = nets[tier]
        if not net:
            continue
        side = "resolved" if net > 0 else "introduced"
        severities = [sev for row_side, t, sev, _e, _c, _ai in items
                      if row_side == side and t == tier]
        if any(sev in ("critical", "fatal") for sev in severities):
            rung = 4
        elif "major" in severities:
            rung = 3
        else:
            rung = 2                    # a run of MINOR rows reaches "better"
        score = (1 if net > 0 else -1) * min(abs(net), rung)
        return max(SCORE_MIN, min(SCORE_MAX, score))
    return 0


# The judge prompt's OWN sub-identifiers, mapped onto the frozen check that owns
# them. Both entries exist because the prompt names the finer-grained id and the
# panel then cites it back:
#   * `FMT-*` is a formatting-sweep RULE id (FMT-P1, FMT-S4, FMT-T9c, ...) and the
#     check that owns the sweep is M20 (2026-09-23: one session failed twice for
#     `check 'FMT-T9C'`, its sibling once for the uppercase spelling);
#   * `Q1`-`Q12` are the WRITING RUBRIC's items, and the frozen check that owns
#     that rubric is J3 ("writing quality, logic, and overclaiming (the Q1-Q12
#     rubric)" -- since 3.5.1 read as "claim calibration, overclaiming AND
#     underclaiming" (the rubric's Q1 carries both directions). The prompt says
#     "a row names its rubric item (Q7)", so the panel
#     cites Q6/Q7/Q11/Q12 -- and the 2026-09-23 round-1 panel shows what the
#     missing mapping costs: 8 of 24 sessions failed, three of them twice and one
#     (judge_t1a4cb6e6_j2) on all three attempts, on nothing but
#     `check 'Q11' is not a frozen check id`; the round burned 3h20m and still
#     finished incomplete.
WRITING_RUBRIC_CHECK = "J3"
_WRITING_RUBRIC_RE = re.compile(r"^Q(?:[1-9]|1[0-2])$")


def _norm_check_id(raw) -> str:
    """Normalize one check id, including the pipeline's OWN rule-id spellings.

    Normalizing here keeps one spelling for the coverage map AND for a ledger
    row's `check`, so a sheet is never failed for citing the finer-grained id the
    pipeline's own prompt prints (see `_WRITING_RUBRIC_RE`).
    """
    cid = str(raw or "").strip().upper().replace(" ", "")
    if cid.startswith("FMT-"):
        return "M20"
    if _WRITING_RUBRIC_RE.match(cid):
        return WRITING_RUBRIC_CHECK
    return cid


def _frozen_check_id(raw) -> str:
    """`_norm_check_id()` mapped onto the FROZEN vocabulary's spelling.

    The frozen ids are zero-pad-free (`M1`..`M24` + `J1`..`J4`; see
    JUDGE_COVERAGE_CHECKS),
    while the defect-ledger dedup CLASS ids are explicitly padded (`M01`; see
    dedup_class_id) and the CLI/prompt text cites `M01`/`M02` as "the normalized
    check id". A judge that writes the padded spelling into its coverage map
    must therefore be read as the same check -- failing a 20-40 minute session
    for a missing `M1` when `M01` is present would be an id-spelling trap of the
    same kind the FMT-*/Q1-Q12 mappings above exist to close.
    """
    cid = _norm_check_id(raw)
    m = _FROZEN_NUMERIC_CHECK_RE.match(cid)
    return f"{m.group(1).upper()}{int(m.group(2))}" if m else cid


def _coverage_disposition(text: str):
    """The leading disposition token, or None.

    The old `startswith(JUDGE_DISPOSITIONS)` matched `cleanup`/`findingsish`
    as `clean`/`findings`: only a whole first word is a disposition (F-052).
    """
    m = re.match(r"^(?:" + "|".join(JUDGE_DISPOSITIONS) + r")(?![a-z0-9_])",
                 str(text or "").strip().lower())
    return m.group(0) if m else None


def judge_comparison_abstained(comp) -> bool:
    """True when a comparison disposed every check as `unable` (a non-judgment)."""
    checks = comp.get("checks") if isinstance(comp, dict) else None
    if not isinstance(checks, dict) or not checks:
        return False
    return all(_coverage_disposition(v) == "unable" for v in checks.values())


def _is_length_guard_check(cid: str) -> bool:
    """True for M18/M19 and their near-miss/padded spellings.

    The length cap used an exact set membership, so a mistyped check id turned
    a caption-length row into an ordinary scoring row and the formatting-minor
    guard never ran (F-026). The id is first mapped onto the FROZEN vocabulary
    (`_frozen_check_id`), so every spelling the validator already reads as M19
    -- including the documented padded `M019` -- enters the same guard; an
    unrecognized suffix (`M19x`, `M18.1`) still matches on the numeric core.
    """
    cid = _frozen_check_id(cid)
    return str(cid or "").upper() in LENGTH_GUARD_CHECKS or bool(
        re.match(r"^M(?:18|19)(?![0-9])", str(cid or "").upper()))


def judge_coverage_problems(comp: dict, where: str, strict: bool) -> tuple:
    """(errors, warnings) for one comparison's per-opponent check coverage.

    Contract v2+ requires a `checks` map on EVERY comparison: one disposition
    (`clean` / `findings` / `unable`, optionally followed by a short detail) for
    every frozen check id. This is the code-side answer to "the judge sweeps
    only its target": a sheet that never looked at an opponent has to say so, and
    a missing id is a failed run, not a style slip.

    The judge's own discovery findings (contract v5) are NOT check ids: they
    live in `judge_review/discovery/` (one disposed file per side) and in the
    ledger rows that cite them, never in this map (see
    `judge_discovery_problems`).
    """
    out_e, out_w = [], []
    emit = out_e.append if strict else out_w.append
    checks = comp.get("checks")
    if not isinstance(checks, dict) or not checks:
        emit(f"{where} has no `checks` coverage map; contract v{JUDGE_CONTRACT_VERSION} "
             f"requires one disposition per frozen check id for EVERY opponent "
             f"({', '.join(JUDGE_COVERAGE_CHECKS)})")
        return out_e, out_w
    have, seen = {}, {}
    ledger_rows = []
    for _side in ("resolved", "introduced"):
        _raw = comp.get(_side)
        if isinstance(_raw, list):
            ledger_rows.extend(row for row in _raw if isinstance(row, dict))
    for raw_id, raw_val in checks.items():
        cid = _frozen_check_id(raw_id)
        if cid in seen:
            # M1 and M01 name the same check. Keeping the later value made the
            # verdict depend on dict order and silently dropped the first
            # disposition; the second spelling is a written conflict, never a
            # replacement (F-051).
            emit(f"{where}.checks lists {raw_id!r} and {seen[cid]!r} under the same "
                 f"normalized check {cid!r}; one disposition per check id")
            continue
        seen[cid] = raw_id
        text = str(raw_val or "").strip().lower()
        if not text:
            emit(f"{where}.checks[{cid!r}] is empty: state one of "
                 f"{'/'.join(JUDGE_DISPOSITIONS)} for every frozen check id")
            continue
        disp = _coverage_disposition(text)
        if disp is None:
            emit(f"{where}.checks[{cid!r}] = {raw_val!r} is not a disposition: it must start "
                 f"with one of {'/'.join(JUDGE_DISPOSITIONS)} as a whole word")
            continue
        if cid not in JUDGE_COVERAGE_CHECKS:
            out_w.append(f"{where}.checks names {cid!r}, which is not a frozen check id of this "
                         f"round; it is ignored")
            continue
        if disp == "clean":
            under = sorted({_frozen_check_id(row.get("check")) for row in ledger_rows
                            if _frozen_check_id(row.get("check")) == cid})
            if under:
                # A check with a defect row cannot be "examined, nothing
                # found": the sheet scored the defect and then certified its
                # own check clean (F-024).
                emit(f"{where}.checks[{cid!r}] = {raw_val!r} marks {cid!r} clean, but the "
                     f"ledger files a defect under that check; dispose it as `findings` "
                     f"with that row, or correct the row's `check` cell")
            tail = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
            basis = re.search(r"(?i)\bbasis\s*:\s*(.*)$", tail)
            reason = basis.group(1) if basis else tail
            if not _coverage_reason_named(reason):
                emit(f"{where}.checks[{cid!r}] = {raw_val!r} states no basis; `clean` means "
                     f"'examined, nothing found', so add the one-line basis "
                     f"(e.g. 'clean -- M3 sweep row: no change')")
        if disp == "unable" and len(text.split()) < 3:
            emit(f"{where}.checks[{cid!r}] = {raw_val!r} states no reason; `unable` means "
                 f"'examined, could not be judged', so say why (the keyword plus at least two "
                 f"words, e.g. 'unable -- the figure is image-only')")
        if disp == "findings":
            if not ledger_rows:
                emit(f"{where}.checks[{cid!r}] = {raw_val!r} claims findings but both "
                     f"`resolved` and `introduced` are empty; the items it examined must "
                     f"appear in one of those ledgers (or the disposition is `clean`/`unable`)")
            else:
                row_checks = {_frozen_check_id(row.get("check")) for row in ledger_rows}
                # A mention of a row's id in the disposition text is not a
                # binding: every check could cite the one M1 row and pass
                # (F-031). The row's own normalized `check` cell must name the
                # check this disposition reports.
                if cid not in row_checks:
                    emit(f"{where}.checks[{cid!r}] = {raw_val!r} claims findings but no "
                         f"`resolved`/`introduced` row names {cid!r} in its `check` cell "
                         f"(or in this disposition); bind the row this check reports, or "
                         f"use `clean`/`unable`")
        have[cid] = text
    missing = [c for c in JUDGE_COVERAGE_CHECKS if c not in have]
    if missing:
        emit(f"{where}.checks omits {len(missing)} frozen check id(s): {', '.join(missing[:8])}"
             + (" ..." if len(missing) > 8 else ""))
    if have and not any(_coverage_disposition(v) in ("clean", "findings")
                        for v in have.values()):
        # Every check abstained: record it, and `aggregate_round` excludes the
        # comparison from the panel's completed coverage instead of counting
        # its zero as agreement (F-034). It is NOT a postcheck error: a scoped
        # repair may legitimately complete a missing map with `unable` rows, and
        # a comparison it cannot judge must be an abstention, not a failed run.
        out_w.append(f"{where}.checks carries no `clean` and no `findings` entry -- every "
                     f"frozen id it disposed is `unable`; the session judged nothing, so "
                     f"this comparison is recorded as an abstention, not an agreement")
    return out_e, out_w


def judge_basis_problems(comp: dict, where: str, strict: bool) -> tuple:
    """(errors, warnings) for one comparison's graded basis (judge contract v5).

    The integer score is a claim about a defect class, and the ledger is what
    makes the claim checkable. The orchestrator enforces the judge prompt's own
    anchors ARITHMETICALLY:

      * `basis` names the tier that DECIDES the comparison -- the first tier, in
        the fixed priority order, whose net is not zero (`correctness` /
        `preservation` / `completeness` / `consistency` / `writing` /
        `formatting`, the `BASIS_TIERS` order; for a net-zero comparison with rows,
        the highest-priority
        tier in which the two versions differ; `none` for a clean 0);
      * `resolved` and `introduced` list the concrete items behind a score
        (tier, severity, <=25-word evidence); an empty ledger means "no content
        difference", which is exactly a 0;
      * the score is DERIVED lexicographically: rows weigh minor 1 / major 2 /
        critical 3 / fatal 4, resolved add and introduced subtract, the first
        non-zero tier's net decides (capped at +-4) and its magnitude is bounded
        by its own rows (MINOR-only <= 2, a MAJOR row <= 3, a CRITICAL/FATAL row
        <= 4);
      * a non-zero score needs at least one item on its own side IN that deciding
        tier;
      * |score| >= 3 needs a MAJOR/CRITICAL/FATAL item there, and |score| = 4 a
        CRITICAL/FATAL one;
      * a length/caption row (M18/M19) is a formatting-tier MINOR row: length
        moves a comparison by at most +-1 and is never a scoring tier.

    `strict` is the contract gate: a sheet written under the current contract must
    satisfy all of it (errors); a legacy sheet (no contract recorded -- its
    sandbox predates the prompt that asks for a ledger) is only warned about:
    never silently mixed into a calibrated panel, and never punished for a rule
    that did not exist when its sandbox was materialized.
    """
    out_e, out_w = [], []
    emit = out_e.append if strict else out_w.append
    prefix = "" if strict else "legacy sheet (no judge-contract version recorded): "
    score = comp.get("score") if is_int(comp.get("score")) else None
    basis = str(comp.get("basis") or "").strip().lower()
    if not basis:
        if strict:
            emit(f"{prefix}{where} has no `basis`; contract v{JUDGE_CONTRACT_VERSION} requires "
                 f"the tier that decides the comparison (the first tier whose net is not zero; "
                 f"for a net-zero comparison, the highest-priority tier in which the two "
                 f"versions differ, and `none` for a clean 0) "
                 f"({'/'.join(BASIS_VALUES)})")
        else:
            out_w.append(f"{where} is UNCALIBRATED: the sheet carries no graded basis, so its "
                         f"integer cannot be checked against the defect classes it claims "
                         f"(contract v{JUDGE_CONTRACT_VERSION} asks for one; the decision record "
                         f"counts these sheets)")
    elif basis and basis not in BASIS_VALUES:
        emit(f"{prefix}{where}.basis {basis!r} is not one of {'/'.join(BASIS_VALUES)}")
    items, bad = [], []
    seen_rows = set()
    for side in ("resolved", "introduced"):
        raw = comp.get(side)
        if raw is None:
            if strict:
                emit(f"{prefix}{where} has no `{side}` list; contract "
                     f"v{JUDGE_CONTRACT_VERSION} requires both lists (they may be empty)")
            continue
        if not isinstance(raw, list):
            emit(f"{prefix}{where}.{side} must be a list of ledger items")
            continue
        for k, item in enumerate(raw):
            norm = _norm_basis_item(item)
            if norm is None:
                bad.append(f"{side}[{k}]")
                continue
            cid = _frozen_check_id(item.get("check")) if isinstance(item, dict) else ""
            row_key = _basis_row_key(side, norm[0], norm[1], norm[2], cid)
            if row_key in seen_rows:
                # One ledger item per defect instance: an identical row supplied
                # twice used to add its weight twice before the cross-sheet census
                # could dedup (the comparison's own score is derived first).
                emit(f"{prefix}{where}.{side}[{k}] duplicates an earlier ledger row "
                     f"(same tier/severity/check/evidence); a defect instance is counted once")
                continue
            seen_rows.add(row_key)
            if len(norm[2].split()) > EVIDENCE_MAX_WORDS:
                emit(f"{prefix}{where}.{side}[{k}].evidence is {len(norm[2].split())} words "
                     f"(schema: <={EVIDENCE_MAX_WORDS})")
            if _is_length_guard_check(cid) and (norm[0] != "formatting" or norm[1] != "minor"):
                emit(f"{prefix}{where}.{side}[{k}]: a length/caption row (`{cid}`) is a "
                     f"formatting-tier MINOR row -- length may enter a comparison by at most +-1 "
                     f"and is never a scoring tier of its own; got tier {norm[0]!r}, severity "
                     f"{norm[1]!r}")
            if cid and cid not in JUDGE_COVERAGE_CHECKS and not DISCOVERY_X_ID_RE.match(cid):
                # A ledger row's `check` cell is DESCRIPTIVE: nothing is looked up
                # by it (the arithmetic reads tier/severity/evidence only), and
                # the row has to be re-checkable, not perfectly labelled. So an id
                # nobody recognizes is REPORTED with what to cite and otherwise
                # ignored -- never a failed 20-40 minute session. The hard
                # contract is the coverage map above ("one disposition per frozen
                # check id"), where a missing id still fails the run, and the
                # FMT-*/Q1-Q12 spellings the prompt itself uses are normalized
                # before this point. An X-* id needs no lookup: it is the judge's
                # OWN discovery id (contract v5), defined by the file it cites in
                # `judge_review/discovery/`, and the row counts like any other.
                out_w.append(f"{prefix}{where}.{side}[{k}].check {cid!r} is not a frozen check id; "
                             f"the row still counts for the arithmetic and the id is kept as "
                             f"written -- cite M1-M24/J1-J4 (the writing rubric's Q1-Q12 items "
                             f"belong to {WRITING_RUBRIC_CHECK}, and an FMT-* sweep rule belongs "
                             f"to M20), or an X-* id from `judge_review/discovery/`")
            items.append((side, norm[0], norm[1], norm[2], cid,
                          bool(cid == "J4" and norm[2].strip().lower().startswith("possible ai"))))
    if bad:
        emit(f"{prefix}{where} has malformed ledger item(s) {bad}: each needs a valid tier "
             f"({'/'.join(BASIS_TIERS)}), a severity ({'/'.join(SEVERITIES)}) and non-empty "
             f"evidence")
    derived = derived_comparison_score(comp)
    deciding = derived_comparison_basis(comp)
    if score is not None and derived is not None and derived != score:
        emit(f"{prefix}{where}: score {score:+d} contradicts its own ledger, from which it is "
             f"DERIVED -- the rows support {derived:+d} under the lexicographic tier order: the "
             f"first tier whose net is not zero decides the comparison (minor 1 / major 2 / "
             f"critical 3 / fatal 4, net capped at +-4 per tier, and the deciding tier's rows "
             f"bound the magnitude)")
    if score is None:
        return out_e, out_w
    supporting = [(t, s, ai) for side, t, s, _e, _c, ai in items
                  if t == deciding
                  and ((side == "resolved" and score > 0) or (side == "introduced" and score < 0))]
    if score != 0 and not supporting:
        emit(f"{prefix}{where}: score {score:+d} has no ledger item on its side in the deciding "
             f"tier ({deciding!r}); a non-zero score must be backed by at least one concrete item "
             f"there, or it is 0")
    if score != 0 and supporting and all(ai for _t, _s, ai in supporting):
        emit(f"{prefix}{where}: every item on the scoring side is a speculative AI-content row "
             f"(`J4` with evidence starting 'possible AI ...'); the standing exemption says such a "
             f"row can never decide a comparison on its own -- corroborate it with a non-AI item "
             f"or score 0")
    if score != 0 and abs(score) >= 3:
        strong = [(t, s, ai) for t, s, ai in supporting
                  if s in ("major", "critical", "fatal")]
        if strong and not any(not ai for _t, _s, ai in strong):
            emit(f"{prefix}{where}: |score| = {abs(score)} rests only on speculative AI-content "
                 f"rows (`J4` with evidence starting 'possible AI ...'); the standing exemption "
                 f"forbids such a row from deciding a comparison on its own")
    if abs(score) >= 4:
        crit = [(t, s, ai) for t, s, ai in supporting
                if s in ("critical", "fatal")]
        if crit and not any(not ai for _t, _s, ai in crit):
            emit(f"{prefix}{where}: |score| = 4 leans on a critical speculative AI-content row "
                 f"alone; the decisive rung needs a CRITICAL/FATAL item that is not a "
                 f"'possible AI ...' row")
    if items and basis and deciding is not None:
        if basis == "none":
            out_w.append(f"{where}.basis is 'none' but the ledger lists {len(items)} item(s); "
                         f"'none' is for a clean 0 with no item on either side -- the deciding "
                         f"tier is {deciding!r}")
        elif basis != deciding:
            # The prompt makes the exact deciding tier mandatory; a warning let
            # a current-contract sheet name the wrong tier and still pass
            # (F-058). Legacy sheets keep the warning.
            emit(f"{where}.basis is {basis!r} but the tier that decides this comparison "
                 f"is {deciding!r} (the FIRST tier whose net is not zero; for a 0, the "
                 f"highest-priority tier in which the two versions differ)")
    return out_e, out_w


def validate_judge_sheet(sj: dict, rec: dict):
    """(errors, warnings) for one judge's scores.json (minimal schema, D1/D4)."""
    errs, warns = [], []
    if not isinstance(sj, dict):
        return ["scores.json is not a JSON object"], warns
    try:
        strict_basis = int(rec.get("contract") or 0) >= JUDGE_CONTRACT_VERSION
    except (TypeError, ValueError):
        strict_basis = False
    labels = rec.get("label_map") or {}
    token = rec.get("judge_target_token")
    if sj.get("run_id") != rec["id"]:
        errs.append(f"run_id mismatch: expected {rec['id']!r}, got {sj.get('run_id')!r}")
    got_tid = sj.get("target_id")
    if token:
        # The judge is issued an opaque session token (provenance-free); the
        # version id itself is deliberately absent from its sandbox.
        if got_tid != token:
            if got_tid == rec["target_id"]:
                warns.append(f"target_id is the raw version id {rec['target_id']!r} instead of "
                             f"this session's opaque token {token!r}; accepted, but the sheet "
                             f"was not written to the blind-judging contract")
            else:
                errs.append(f"target_id mismatch: expected this session's opaque token {token!r}, "
                            f"got {got_tid!r}")
    elif got_tid != rec["target_id"]:
        errs.append(f"target_id mismatch: expected {rec['target_id']!r}, got {got_tid!r}")
    # The judge is never told the round (blinding), so the sheet's "round" is
    # not a claim the session can be held to: the run record holds the real one.
    # A sheet that omits it is accepted, and a sheet that carries a DIFFERENT
    # round is a note (a judge that watched which sandbox it was staged in), not
    # a failure -- the session's provenance-free token already ties the sheet to
    # the right target, and failing a 30-minute judgement over an invented field
    # would only cost a retry.
    if sj.get("round") is not None and sj.get("round") != rec["round"]:
        warns.append(f"the sheet names round {sj.get('round')!r} but this run is round "
                     f"{rec['round']}; the round is never part of a judge prompt and is ignored")
    if sj.get("judge_index") != rec["judge_index"]:
        warns.append(f"judge_index mismatch: expected {rec['judge_index']}, "
                     f"got {sj.get('judge_index')!r}")
    comps = sj.get("comparisons")
    if not isinstance(comps, list) or not comps:
        errs.append("comparisons is missing or empty (one entry per opponent label is required)")
        comps = []
    seen = set()
    for i, c in enumerate(comps):
        if not isinstance(c, dict):
            errs.append(f"comparisons[{i}] is not an object")
            continue
        raw_label = c.get("opponent_label")
        label = _norm_opponent_label(raw_label)
        if not label or label not in labels:
            warns.append(f"comparisons[{i}] uses opponent_label {raw_label!r}, which was not issued "
                         f"to this run -- the aggregator skips it")
            continue
        if label != raw_label:
            warns.append(f"comparisons[{i}] opponent_label {raw_label!r} was normalised to "
                         f"{label!r} (case/whitespace slip; accepted)")
        if label in seen:
            errs.append(f"duplicate comparison for label {label!r}")
        seen.add(label)
        s = c.get("score")
        if not is_int(s) or not (SCORE_MIN <= s <= SCORE_MAX):
            errs.append(f"comparisons[{i}].score must be an integer in {SCORE_MIN}..{SCORE_MAX}, "
                        f"got {s!r}")
        else:
            berrs, bwarns = judge_basis_problems(c, f"comparisons[{i}]", strict=strict_basis)
            errs.extend(berrs)
            warns.extend(bwarns)
            cerrs, cwarns = judge_coverage_problems(c, f"comparisons[{i}]", strict=strict_basis)
            errs.extend(cerrs)
            warns.extend(cwarns)
        reason = c.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            warns.append(f"comparisons[{i}] has no reason text (schema: <=30 words)")
        elif len(reason.split()) > 30:
            warns.append(f"comparisons[{i}].reason is {len(reason.split())} words (schema: <=30)")
    missing = sorted(set(labels) - seen)
    if missing:
        # An incomplete sheet is not a style problem: it silently shrinks the
        # panel of every other version and can decide a round. It is a failed run.
        errs.append(f"comparisons omit {len(missing)} issued label(s): {missing} (the prompt "
                    f"requires exactly one entry per issued opponent label)")
    notes = sj.get("notes")
    if isinstance(notes, str) and len(notes.split()) > 80:
        warns.append(f"notes is {len(notes.split())} words (schema: <=80)")
    for forbidden in ("overall", "total", "weighted", "mean", "rank"):
        if forbidden in sj:
            warns.append(f"scores.json carries a {forbidden!r} aggregate field; aggregation is "
                         f"code's job and the field is ignored")
    return errs, warns


JUDGE_DISCOVERY_DIR = "judge_review/discovery"
# The spellings that DISPOSE a judge discovery row: the judge block's own
# `clean -- checked: ...` and the review skill's `no anomalies -- checked: ...`
# (the block tells the judge to read that skill, and the module's own
# `_DISCOVERY_STATUS_TOKENS` already accepts both for the review's probes).
JUDGE_DISPOSITION_RE = re.compile(
    r"\b(?:clean|finding|unable|unknown|limitation|no anomal(?:y|ies))\b", re.I)


def judge_discovery_problems(sb: Path, rec: dict) -> tuple:
    """(errors, warnings) for the judge's OWN discovery pass (judge contract v5).

    The judge is COMPLETELY blind to provenance and is handed NO discovery
    list, so the classes the frozen checklist does not own are re-derived by
    the judge itself: one bounded pass over every side -- `target.md` plus one
    `<label>.md` per opponent label under `judge_review/discovery/` -- with the
    same candidates and depth for each side, and every candidate disposed
    (`clean -- checked: <locations>`, or a finding row with a location, a
    category, a severity and a verbatim evidence quote). Those files are the
    only instrument for those classes; a pass that never ran is
    indistinguishable from one that found nothing, so a missing or empty file
    FAILS the run (structural softness is reported as a warning instead).
    """
    labels = [str(l) for l in (rec.get("label_map") or {})]
    sides = ["target"] + labels
    dd = sb / JUDGE_DISCOVERY_DIR
    out_e, out_w = [], []
    missing = [s for s in sides if not (dd / f"{s}.md").is_file()]
    if len(missing) == len(sides):
        out_e.append(
            f"{JUDGE_DISCOVERY_DIR}/ is missing: contract v{JUDGE_CONTRACT_VERSION} requires "
            f"the judge's OWN discovery pass over every side (one disposed file per side: "
            f"target.md plus one <label>.md per opponent label). No discovery list is handed to "
            f"a judge, so this pass is the only instrument for the classes the frozen sweeps do "
            f"not own, and an unrun pass is indistinguishable from one that found nothing")
        return out_e, out_w
    if missing:
        out_e.append(
            f"{JUDGE_DISCOVERY_DIR}/ has no file for {len(missing)} side(s): "
            f"{', '.join(missing[:6])}" + (" ..." if len(missing) > 6 else "")
            + " -- the SAME candidates and depth are required for the target AND every "
              "opponent, so a side without a file was not passed with equal scrutiny")
    # The pass is per SIDE: a row's X id must be a finding THAT side's own file
    # recorded, or a judge can borrow the other side's evidence for a defect it
    # never re-derived there (F212).
    defined = {}
    candidate_rows = {}       # (side, candidate key) -> row evidence
    x_candidate = {}          # (side, X id) -> candidate key
    for side in sides:
        p = dd / f"{side}.md"
        if not p.is_file():
            continue
        rows = _discovery_rows(p)
        if not rows:
            out_e.append(
                f"{JUDGE_DISCOVERY_DIR}/{side}.md carries no table rows: the pass enumerates the "
                f"shared seed candidates (plus at least two of the judge's own) and disposes "
                f"every one (`clean -- checked: <locations>` or a finding row)")
            continue
        if len(rows) < 5:
            out_w.append(
                f"{JUDGE_DISCOVERY_DIR}/{side}.md carries {len(rows)} row(s): the pass's seed "
                f"list alone is larger than that -- a handful of rows looks like a placeholder")
        ids_in_file = []
        for r in rows:
            text = _row_text(r)
            # The shape gate applies to the DISPOSITION cell, not any mention:
            # a clean row saying "(no finding)" is not a finding row.
            disp_cell = ""
            for _k, _v in r.items():
                if str(_k or "").strip().lower() in ("disposition", "status", "verdict"):
                    disp_cell = " ".join(str(_v or "").split()); break
            if not disp_cell:
                for _v in reversed(list(r.values())):
                    _cell = " ".join(str(_v or "").split())
                    if JUDGE_DISPOSITION_RE.search(_cell):
                        disp_cell = _cell; break
            # A finding row may spell its disposition `finding`, `major
            # finding`, ...; only a NEGATED mention ("no finding", "no new
            # finding") is not one.
            _is_finding_row = bool(re.search(r"(?i)\bfinding\b", disp_cell)) \
                and not re.search(
                    r"(?i)\b(?:no|not|without)\s+(?:new\s+|additional\s+|further\s+)?"
                    r"findings?\b", disp_cell)
            # The candidate key is how the same class is paired across sides.
            # The judge's contract says the SAME candidates are probed on every
            # side, so the class/candidate cell is that key.
            _key = ""
            for _k, _v in r.items():
                if re.match(r"(?i)^(class|candidate|seed|issue[ _-]?class)\b",
                            str(_k or "").strip()):
                    _key = " ".join(str(_v or "").split()).lower()
                    break
            if not _key:
                _vals = list(r.values())
                _key = " ".join(str(_vals[0] if _vals else "").split()).lower()
            _side_key = _norm_opponent_label(side)
            if _key:
                candidate_rows[(_side_key, _key)] = {
                    "disp": disp_cell, "text": text,
                    "finding": _is_finding_row,
                    "limitation": bool(re.search(
                        r"(?i)\b(?:limitation|could\s+not\s+probe|not\s+readable|"
                        r"not\s+applicable|unable|unknown)\b", disp_cell)),
                    "clean_checked": bool(
                        re.search(r"(?i)\bclean\b", disp_cell)
                        and re.search(r"(?i)\bchecked\b", disp_cell)),
                }
            if _is_finding_row:
                # A finding row carries location, category (0-5), severity and
                # a verbatim evidence quote (F038). A bare digit is not a
                # category: `p. 2`/`line 4` used to satisfy the check (F12).
                _has_sev = bool(re.search(r"(?i)\b(?:fatal|critical|major|minor)\b", text))
                _cat_cell = next((str(v or "").strip() for k, v in r.items()
                                  if re.match(r"(?i)^cat(?:egory)?\b",
                                              str(k or "").strip())), "")
                _has_cat = bool(re.fullmatch(r"[0-5]", _cat_cell)
                                or re.search(r"(?i)\bcategory\b\s*[:=]?\s*[0-5]\b", text))
                _has_loc = bool(re.search(
                    r"[\w./-]+\.(?:md|txt|tex|docx|doc|json|csv|tsv|py|bib|pdf|xlsx?|"
                    r"html?|xml)\b|\bline\s*\d+|\bp\.?\s*\d+\b", text, re.I))
                _has_quote = bool(re.search(r"`[^`]{3,}`|[\"'][^\"']{4,}[\"']", text))
                if not (_has_sev and _has_cat and (_has_loc or _has_quote)):
                    out_e.append(
                        f"{JUDGE_DISCOVERY_DIR}/{side}.md has a `finding` row without the "
                        f"required location/category/severity/verbatim evidence: "
                        f"{text[:110]!r}")
            if not JUDGE_DISPOSITION_RE.search(text):
                out_w.append(f"{JUDGE_DISCOVERY_DIR}/{side}.md has a row with no disposition "
                             f"cell (`clean -- checked: <locations>` or a finding row): "
                             f"{text[:90]!r}")
            elif re.search(r"(?i)\bunknown\b", disp_cell) \
                    and not re.search(r"(?i)\bunknown\b\s*(?:--|\u2014|\u2013|:|-)\s*\S.{2,}",
                                      disp_cell):
                # The contract is `unknown -- counterpart undecidable: <why>`.
                # A bare `unknown` states no reason and is not a disposition (F067).
                out_e.append(f"{JUDGE_DISCOVERY_DIR}/{side}.md has a bare `unknown` row "
                             f"without a reason; write `unknown -- counterpart undecidable: "
                             f"<why>`: {text[:90]!r}")
            elif (re.search(r"(?i)\b(?:clean|no anomal(?:y|ies))\b", text)
                  and not re.search(r"(?i)\bchecked\b", text)):
                # The block's clean closure is `clean -- checked: <locations>`,
                # and the review's own D3 check fails a probe closed "no
                # anomalies" with nothing named: a bare `clean` states no
                # coverage at all. Reported as a warning (structural softness
                # is a warning here; only a missing/empty file fails).
                out_w.append(f"{JUDGE_DISCOVERY_DIR}/{side}.md closes a row `clean` without "
                             f"naming the checked locations (the closure is `clean -- checked: "
                             f"<locations>`): {text[:90]!r}")
            for fid in re.findall(r"(?<![A-Za-z0-9])X-\d+(?![A-Za-z0-9])", text):
                if fid in ids_in_file:
                    out_w.append(f"{JUDGE_DISCOVERY_DIR}/{side}.md lists finding id {fid} more "
                                 f"than once (one row per candidate, ids unique within the file)")
                ids_in_file.append(fid)
                defined.setdefault(_norm_opponent_label(side), set()).add(fid)
                if _key:
                    x_candidate[(_norm_opponent_label(side), fid)] = _key
    # Every X-* id a ledger row cites must be a finding the pass recorded FOR
    # THAT ROW'S SIDE: `resolved` names the OPPONENT's defect and `introduced`
    # the TARGET's, and one file per side is the evidence the row cites. Resolving
    # against the union of all sides accepted a cross-side citation with no
    # warning (F212).
    cited = set()
    sj = scores_json_of(sb, str(rec.get("kind") or "judge"))
    if isinstance(sj, dict):
        for comp in (sj.get("comparisons") or []):
            if not isinstance(comp, dict):
                continue
            label = _norm_opponent_label(comp.get("opponent_label"))
            for kind, row_side in (("resolved", label), ("introduced", "target")):
                for item in (comp.get(kind) or []):
                    if not isinstance(item, dict):
                        continue
                    cid = _frozen_check_id(item.get("check"))
                    if DISCOVERY_X_ID_RE.match(cid):
                        _counterpart = ("target" if kind == "resolved" else label)
                        cited.add((row_side, cid, _counterpart))
    unknown = sorted(
        f"{cid} ({row_side} side)" for row_side, cid, _cp in cited
        if cid not in defined.get(row_side, set()))
    if unknown:
        out_w.append(
            f"{len(unknown)} ledger row(s) cite an X-* id the discovery file for that row's "
            f"own side never defines ({', '.join(unknown[:6])}): a `resolved` row cites the "
            f"opponent's finding and an `introduced` row the target's -- the file for that "
            f"side gives the evidence the row cites")
    # BOTH SIDES MUST BE DECIDABLE. An absence row is only evidence when the
    # side that does not carry the class probed the SAME candidate and disposed
    # it `clean -- checked`. Only the per-file shape was checked, so a row
    # could score an absence against an unprobed/limited counterpart
    # (F90-20261126).
    for row_side, cid, counterpart in sorted(cited):
        if cid not in defined.get(row_side, set()):
            continue
        key = x_candidate.get((_norm_opponent_label(row_side), cid))
        if not key:
            out_w.append(
                f"{JUDGE_DISCOVERY_DIR}/{row_side}.md finding {cid} carries no candidate "
                f"key (the class/candidate cell), so the both-sides decisability rule "
                f"cannot be checked")
            continue
        other = candidate_rows.get((_norm_opponent_label(counterpart), key))
        if other is None:
            out_e.append(
                f"ledger row cites {cid} ({row_side}) for candidate {key!r}, but "
                f"{JUDGE_DISCOVERY_DIR}/{counterpart}.md has no row for that candidate: "
                f"the pair is undecidable and the row must not be scored")
        elif other["finding"] or not other["clean_checked"] or other["limitation"]:
            out_e.append(
                f"ledger row cites {cid} ({row_side}) for candidate {key!r}, but the "
                f"counterpart {JUDGE_DISCOVERY_DIR}/{counterpart}.md did not dispose the "
                f"same candidate `clean -- checked` ({other['disp'][:80]!r}): the pair is "
                f"undecidable and the row must not be scored")
    return out_e, out_w


def postcheck_judge(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    # BLIND GROUNDING, VERIFIED WITHOUT LEAKING: recompute the code-side evidence
    # of the judge's OWN blinded target (orchestrator-side only -- nothing is
    # seeded into the sandbox, so the judge cannot lean on it) and check that the
    # judge produced the M18/M19/M20 rows itself. A missing row is a warning, not
    # a failure: the panel's validity must not depend on an agent's file naming.
    cl_scan_ok = False
    try:
        ev = code_side_evidence(ctx, sb / "target", f"{rec['id']}:judge")
        # `code_side_evidence` CATCHES its own scan exception and returns
        # {"format": {"error": ...}}; the old code then found no rows and
        # certified FMT-CL1 (F10). Treat the recorded error as a failed scan.
        _fmt_error = (ev.get("format") or {}).get("error")
        if _fmt_error:
            raise RuntimeError(f"format scan: {_fmt_error}")
        rec["judge_evidence"] = ev
        write_json_atomic(ctx.reports_dir / f"judge_evidence_{rec['id']}.json", ev)
        cap_n = int((ev.get("captions") or {}).get("count") or 0)
        len_n = len(((ev.get("lengths") or {}).get("rows")) or [])
        fmt_n = len(((ev.get("format") or {}).get("rows")) or [])
        missing = [name for n, name in ((cap_n, "M18_caption_words.md"),
                                        (len_n, "M19_length.md"),
                                        (fmt_n, "M20_formatting.md"))
                   if n and not (sb / "judge_review" / "artifacts" / name).is_file()]
        if missing:
            warns.append(
                f"BLIND JUDGE GROUNDING: the blinded target carries code-side rows (M18 {cap_n}, "
                f"M19 {len_n}, M20 {fmt_n}) but the judge produced no {', '.join(missing)} "
                f"artifact under judge_review/artifacts/ -- its own numbers are therefore not "
                f"auditable; the orchestrator's scan of target/ is recorded in "
                f"reports/judge_evidence_{rec['id']}.json. Nothing was seeded into the sandbox "
                f"(the judge stays blind).")
        # A cover letter formatted in the MANUSCRIPT template (FMT-CL1) is a
        # target defect the judge must catch and consider, whatever the other
        # versions carry; an OK closure needs the journal's own quoted override.
        # It is computed here but ENFORCED OUTSIDE the try: the cover-letter
        # gate is a hard `errs` family, and leaving it inside let any exception
        # in the scan/report write downgrade it to a warning (F137).
        cl_target = [r for r in ((ev.get("format") or {}).get("rows") or [])
                     if str(r.get("rule") or "").upper() in COVER_LETTER_STAMP_RULES]
        cl_scan_ok = True
    except Exception as e:                                            # noqa: BLE001
        cl_target = []
        warns.append(f"BLIND JUDGE GROUNDING: the code-side scan of the blinded target failed "
                     f"({type(e).__name__}: {e})")
    if not cl_scan_ok:
        # A scan that could not run did not find "no cover letter": fail CLOSED
        # (the comment above already promised the gate was enforced outside the
        # try, while `cl_target = []` silently switched it off) (F003).
        errs.append("FMT-CL1: the code-side scan of the blinded target could not run, so the "
                    "cover-letter gate is UNVERIFIED; re-run the judge or check the report "
                    "manually")
    if cl_target:
        try:
            errs.extend(judge_cover_letter_artifact_problems(sb, cl_target))
        except Exception as e:                                        # noqa: BLE001
            # Fail CLOSED: a checker that cannot run is not a pass.
            errs.append(f"FMT-CL1: the cover-letter artifact check could not be run "
                        f"({type(e).__name__}: {e}); the judge's cover-letter gate is "
                        f"unverified")
    sj = scores_json_of(sb, rec["kind"])
    marker = marker_json(sb, rec["kind"])
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    if sj is not None:
        verrs, vwarns = validate_judge_sheet(sj, rec)
        errs.extend(verrs)
        warns.extend(vwarns)
        rec["scores"] = sj if not verrs else None
    else:
        rec["scores"] = None
        if isinstance(marker, dict) and marker.get("stage") == "judge" \
                and marker.get("status") == "complete":
            errs.append("scores.json is missing or unparseable although the marker claims "
                        "completion")
        else:
            stray = (stray_signal_note(sb, rec, SCORES_FILE)
                     or stray_signal_note(sb, rec, MARKER_FILE))
            errs.append("no completion signal: scores.json is missing/unparseable and no judge "
                        "marker exists"
                        + (f" -- {stray}" if stray else
                           " -- both belong in the sandbox ROOT, next to PROMPT.md"))
    if isinstance(marker, dict):
        if marker.get("stage") not in (None, "judge"):
            errs.append(f"marker stage mismatch: expected 'judge', got {marker.get('stage')!r}")
        if marker.get("run_id") not in (None, rec["id"]):
            errs.append(f"marker run_id mismatch: expected {rec['id']!r}, "
                        f"got {marker.get('run_id')!r}")
        if marker.get("status") == "failed":
            errs.append(f"agent reported failure: {str(marker.get('error'))[:300]}")
    else:
        warns.append(f"{MARKER_FILE} missing (scores.json alone is accepted as the judge signal)")
    # The panel's premise is that every judgement is grounded in the frozen sweep
    # review. That work lives in judge_review/ -- require it, and require the
    # visual-inspection record when the field contains Word documents.
    jr = sb / "judge_review"
    if not jr.is_dir():
        errs.append("judge_review/ is missing: the judge prompt requires the frozen-sweep review "
                    "(inventory + per-sweep artifacts) to be written there, and the panel's "
                    "grounding cannot be verified without it")
    elif not any(p.is_file() for p in jr.rglob("*")):
        errs.append("judge_review/ exists but is empty: at least the corpus inventory and the "
                    "sweep artifacts are required there")
    # Contract v5: the judge's OWN discovery pass (no list is handed to a judge,
    # so the classes no frozen check owns are re-derived by every side).
    derrs, dwarns = judge_discovery_problems(sb, rec)
    errs.extend(derrs)
    warns.extend(dwarns)
    if word_docs_present([sb / "target", sb / "field"]):
        check_visual_artifact(jr / "artifacts" / "VIS_visual.md",
                              f"the visual-inspection record {VISUAL_ARTIFACT_JUDGE}",
                              errs, warns, sandbox=sb, render_roots=[jr])
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# --- the LINEAR revision chain's postchecks --------------------------------
# These run only when the agent process exited cleanly (a process failure is
# recorded before the postcheck); each validates the step's OWN product, never
# the parent's, and a failure fails that step alone.
def postcheck_revision_audit(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    r = int(rec.get("round") or 0)
    parent = ctx.run(rid_for_fresh(r, revise_vid(_chain_index(rec)))) or {}
    rows = rec.get("revision_deleted_rows")
    if rows is None:
        rows = deletion_audit_rows(
            sb / "base", sb / REVISED_DIR,
            exempt_removed=pipeline_removed_sentences(parent, with_document=True),
            skipped=[])
    before = rec.get("revision_audit_readonly")
    if before is None:
        # The snapshot must be taken BEFORE the session. A rebuilt run always
        # stores one; if a legacy record has none, record the fact instead of
        # pretending the read-only areas were checked.
        warns.append("no pre-session read-only snapshot was recorded; the audit's "
                     "read-only areas could not be compared")
        before = revision_audit_readonly_snapshot(sb)
    res = {"rc": 0, "dur": float(rec.get("last_duration") or 0.0), "error": ""}
    audit_rec = revision_audit_result(rec, sb, res, before, rows)
    rec["revision_audit"] = audit_rec
    if audit_rec["status"] != "done":
        errs.append(audit_rec["error"])
    return (not errs), errs, warns, None


def postcheck_revision_repair(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    r = int(rec.get("round") or 0)
    rows = _revision_plan_rows(sb) or []
    res = {"rc": 0, "dur": float(rec.get("last_duration") or 0.0), "error": ""}
    repair_rec = revision_repair_result(rec, sb, rows, res)
    rec["revision_repair"] = repair_rec
    if repair_rec["status"] != "done":
        errs.append(repair_rec["error"])
        return False, errs, warns, None
    # The repaired bytes must still be a valid revise package: run the SAME
    # package postcheck the nested chain runs after its repair.
    # The repair session is not an authoring stage and is not asked to write a
    # completion marker; the repaired package IS complete by construction (it is
    # the accepted arm plus the plan). Write the marker this postcheck reads, so
    # the package check judges the bytes and the bookkeeping it actually owes.
    marker = sb / MARKER_FILE
    if not marker.is_file() or marker.is_symlink():
        write_bytes_atomic(marker, b'{"status": "complete", "stage": "revise", '
                                  b'"summary": {}, '
                                  b'"generated_by": "linear-chain-repair"}\n')
    parent = ctx.run(rid_for_fresh(r, revise_vid(_chain_index(rec)))) or {}
    check = dict(parent)
    check["sandbox"] = str(sb.relative_to(ctx.root))
    check["revision_repair"] = repair_rec
    ok, perrs, pwarns, _ = postcheck_revise(ctx, check)
    errs.extend(perrs)
    warns.extend(pwarns)
    return (not errs), errs, warns, None


def postcheck_repair_verify(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    data = read_json(sb / "AUDIT.json", revive=False, lenient=True)
    rows = data.get("rows") if isinstance(data, dict) else None
    blocked = data.get("blocked") if isinstance(data, dict) else None
    if not isinstance(rows, list) or not isinstance(blocked, list):
        errs.append("AUDIT.json is missing or malformed (the verifier must write "
                    "{\"rows\": [], \"blocked\": []} in the sandbox root)")
        rows, blocked = [], []
    reasons = []
    if rows:
        reasons.append(f"the repaired package still has {len(rows)} unresolved defect(s) "
                       f"against the plan: "
                       + "; ".join(str(x.get("id") or x.get("location") or "?")[:80]
                                   for x in rows[:6] if isinstance(x, dict)))
    if blocked:
        reasons.append("verification requires manual work: " + str(blocked)[:400])
    # NO LOOPBACK: a verification verdict never re-enters the repair. The
    # repaired candidate stays a candidate; the unresolved reasons are WARNINGS
    # recorded for the author (decision.json + REVISION_VERIFY_WARNINGS.md), who
    # fixes them by hand in a later revision, not by another automatic pass.
    warns.extend(reasons)
    rec["repair_verify"] = {"status": "done", "rows": len(rows),
                            "blocked": len(blocked), "warnings": list(reasons)}
    return True, [], warns, None


# One handler per run kind. `check_run_kind_support`/`run_kind_support_problems`
# compare this table with REBUILD_HANDLERS and with the round's own plan, so a
# stage that is planned but cannot be judged (or cannot be rebuilt after a
# failed attempt) is reported before its agents are launched.
POSTCHECK_HANDLERS = {
    "a1": postcheck_a1,
    "revision_audit": postcheck_revision_audit,
    "revision_repair": postcheck_revision_repair,
    "repair_verify": postcheck_repair_verify,
    "rewrite": postcheck_rewrite,
    "guided_review": postcheck_review,
    "cold_start_review": postcheck_cold_start_review,
    "review_audit": postcheck_audit,
    "audit": postcheck_audit,
    "revise": postcheck_revise,
    "integrate": postcheck_integrate,
    "judge": postcheck_judge,
}


def run_kind_support_problems(ctx: Ctx) -> list:
    """Kinds this root's plan can produce that some dispatch table cannot handle.

    Pure and cheap; returns one sentence per broken kind ([] when every planned
    kind is postcheckable AND rebuildable). Called before a round launches its
    agents: a missing REBUILDER is invisible until a run fails, and then it
    costs the whole round (see REBUILD_HANDLERS).
    """
    problems = []
    try:
        rounds = max(1, int(ctx.rounds_count()))
    except Exception:                                            # noqa: BLE001
        rounds = 1
    kinds = set()
    for r in range(1, rounds + 1):
        try:
            kinds.update(str(e.get("kind") or "") for e in round_run_plan(ctx, r))
        except Exception:                                        # noqa: BLE001
            continue                    # an unplannable round is reported elsewhere
    for kind in sorted(k for k in kinds if k):
        missing = [table for table, reg in (("postcheck", POSTCHECK_HANDLERS),
                                            ("rebuild", REBUILD_HANDLERS))
                   if kind not in reg]
        if missing:
            problems.append(f"run kind {kind!r} has no {' and no '.join(missing)} handler")
    return problems


# =====================================================================
# JOURNAL REVISION STAGES (options 1-4)
#   feedback   (transfer/resubmit)   enumerate the decision letter's concerns
#   concerns   (major/minor)         the same ledger + the finding list the one
#                                    scoped revision session consumes
#   response   (resubmit/major/minor) the point-by-point response letter
# The stages never touch the submission corpus they read: `base/` is a copy of
# the round's base, the feedback files are copied into `feedback/`, and the
# deliverables land in `concerns/` / `guided_review/` / `response/` at the sandbox
# root -- outside every corpus directory, so no judge view or package carries
# them.
# =====================================================================

def _stage_original_submission(ctx: Ctx, sb: Path) -> dict:
    """Stage the reviewer-visible submission under `feedback/original_submission/`.

    When the corpus keeps the version the PREVIOUS journal's editors/reviewers
    saw at `human_review_feedback/original_submission/`, every journal stage
    needs it beside the letter: a reviewer quote often refers to text that the
    current `base/` has already changed, so a concern's disposition cannot be
    decided from the letter alone. The copy is byte-for-byte, READ-ONLY and
    SEPARATE from `feedback/files/` (the letter source): a manuscript inside the
    feedback area must never be enumerated as feedback text, seeded as a
    concern, or treated as the current submission.
    """
    dirs = human_original_submission_dirs(ctx.pristine)
    label = f"{HUMAN_FEEDBACK_DIR}/{ORIGINAL_SUBMISSION_DIRNAME}"
    info = {"present": False, "label": label, "files": [],
            "note": ("the manuscript version the editors/reviewers of the previous journal "
                     "actually saw -- EVIDENCE, not the current submission (base/) and not a "
                     "feedback document")}
    if not dirs:
        return info
    root = sb / "feedback" / ORIGINAL_SUBMISSION_DIRNAME
    # Re-materialization (a retry) must start from a clean tree: the previous
    # attempt's copy is READ-ONLY (files and directories), so writing over it
    # would fail on the permission bits.
    if root.exists():
        rmtree_force(root, ignore_errors=True)
        if root.exists():
            make_tree_writable(root)
    root.mkdir(parents=True, exist_ok=True)
    for path, _dir_label in dirs:
        for p in sorted(_iter_tree_files(path, follow_dir_links=True)):
            rel = p.relative_to(path).as_posix()
            dest = root / rel
            if dest.is_dir():
                rmtree_force(dest, ignore_errors=True)
            elif dest.exists():
                with contextlib.suppress(OSError):
                    dest.unlink()
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)
            info["files"].append(f"{ORIGINAL_SUBMISSION_DIRNAME}/{rel}")
    # Harden the staged copy: the evidence contract is read-only, and a write
    # through the sandbox copy must fail exactly like a write through the
    # canonical `non_revised/human_review_feedback/` link.
    make_tree_readonly(root)
    info["present"] = True
    # The feedback/ tree is agent-writable and this materializer runs again on a
    # retry: an atomic replace never writes through a planted symlink (F28).
    write_text_atomic(
        sb / "feedback" / "ORIGINAL_SUBMISSION.md",
        "# original_submission/ -- the reviewer-visible manuscript (EVIDENCE)\n\n"
        "This directory is the manuscript version the editors/reviewers of the\n"
        "PREVIOUS journal actually saw. It is NOT the current submission: `base/`\n"
        "is the submission under review/revision, and this copy is supplied only\n"
        "so the raised concerns can be understood. Use it to resolve what a\n"
        "reviewer's quote refers to and to decide whether `base/` already answers\n"
        "a concern. Never edit or copy its text into a candidate package, never\n"
        "sweep, count or quote it as the authors' current prose, and never give a\n"
        "`to-fix` concern a location that exists only in `original_submission/`.\n"
        f"\nFiles ({len(info['files'])}): " + ", ".join(sorted(info["files"])) + "\n")
    return info


def original_submission_staging_problems(ctx: Ctx, sb: Path) -> list:
    """Byte-for-byte verification of the staged reviewer-visible submission.

    The stage's own copy under `feedback/original_submission/` is an INPUT like
    the canonical evidence area: the session may read it, never edit, drop or
    add a file. Checked after every feedback/concerns attempt so a manuscript
    the previous journal's reviewers saw can never be silently altered on its
    way into the concern ledger or the revision sandboxes.
    """
    dirs = human_original_submission_dirs(ctx.pristine)
    root = sb / "feedback" / ORIGINAL_SUBMISSION_DIRNAME
    errs = []
    if not dirs:
        if root.exists():
            errs.append(f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/ exists although the corpus's "
                        f"{HUMAN_FEEDBACK_DIR}/ area carries no {ORIGINAL_SUBMISSION_DIRNAME}/ "
                        f"directory: remove it -- evidence is staged from the corpus, never "
                        f"invented by the session")
        return errs
    if not root.is_dir():
        return [f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/ is missing: the corpus carries the "
                f"reviewer-visible submission and every journal stage must receive it read-only"]

    def entries(base: Path) -> dict:
        out = {}
        for p in sorted(_iter_tree_files(base, follow_dir_links=True)):
            try:
                out[p.relative_to(base).as_posix()] = sha256_file(p)
            except OSError as e:
                errs.append(f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/{p.name} is unreadable: {e}")
        return out

    want = {}
    for path, _label in dirs:
        want.update(entries(path))
    have = entries(root)
    for rel in sorted(want):
        if rel not in have:
            errs.append(f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/{rel} was dropped: the "
                        f"reviewer-visible submission is READ-ONLY evidence")
        elif have[rel] != want[rel]:
            errs.append(f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/{rel} was modified: the "
                        f"reviewer-visible submission is READ-ONLY evidence")
    for rel in sorted(set(have) - set(want)):
        errs.append(f"feedback/{ORIGINAL_SUBMISSION_DIRNAME}/{rel} was added: the staged copy "
                    f"must stay byte-for-byte identical to the corpus's evidence")
    return errs


def _checked_staging_dir(path: Path) -> None:
    """Create one agent-writable staging directory without following a link.

    The stage sandbox is reused across attempts, so a previous attempt can leave
    `feedback/files` (or `feedback/` itself) as a symlink to an outside
    directory. `mkdir(exist_ok=True)` follows it and the raw `shutil.copy2` then
    writes the editors' letter outside the sandbox (F14). Refuse any symlinked
    component BEFORE the directory is created or used; the text writer already
    guards its own path, but that guard runs too late for the raw copy.
    """
    path = Path(path)
    try:
        _refuse_symlinked_read_parent(path / "_")
    except OSError as e:
        die(f"refusing to stage feedback into {path}: {e}. A staged feedback "
            f"directory must be a real directory inside the run sandbox, never a "
            f"link to an outside path")
    if path.is_symlink():
        die(f"refusing to stage feedback into {path}: it is a symlink (a staged "
            f"feedback directory must be a real directory inside the run sandbox)")
    if path.exists() and not path.is_dir():
        die(f"refusing to stage feedback into {path}: it exists and is not a directory")
    path.mkdir(parents=True, exist_ok=True)


def _write_journal_feedback_inputs(ctx: Ctx, sb: Path) -> list:
    """Copy the feedback into `feedback/` and write the concern seed.

    The ORIGINAL files are copied byte-for-byte under `feedback/files/` (the
    session may need to quote them exactly) and a text rendering lands under
    `feedback/text/` (docx/pdf converted when possible). The pre-filtered LLM
    review of the corpus's `llm_review_feedback/` area is staged the same way
    under `feedback/llm/files/` + `feedback/llm/text/`, and every seed candidate
    carries its `origin` so the ledger can never blur the two voices. A file
    that cannot be rendered is recorded in `feedback/unparsed.txt` instead of
    being dropped silently. The reviewer-visible submission, when the corpus
    carries one, is staged READ-ONLY and separately under
    `feedback/original_submission/` (see _stage_original_submission) so it is
    never seeded as feedback.
    """
    files = journal_feedback_files(ctx)
    llm_files = journal_llm_feedback_files(ctx)
    if not files and not llm_files:
        die(f"no review feedback was found: put the editors'/reviewers' comments (and/or the "
            f"false-positive-filtered LLM review) in the corpus's {HUMAN_FEEDBACK_DIR}/ or "
            f"{LLM_FEEDBACK_DIR}/ area (any file name), or name the letter with "
            f"`setup --journal-feedback FILE` (or `set-revision-mode ... --journal-feedback "
            f"FILE`). The legacy shape also works: a feedback-named file anywhere in the corpus "
            f"(feedback / referee / reviewer / editor, or decision-letter/notice/email in its name), typically under "
            f"raw_data/.")
    previous = journal_previous_responses(ctx)
    _checked_staging_dir(sb / "feedback" / "files")
    _checked_staging_dir(sb / "feedback" / "text")
    if llm_files:
        _checked_staging_dir(sb / "feedback" / "llm" / "files")
        _checked_staging_dir(sb / "feedback" / "llm" / "text")
    if previous:
        _checked_staging_dir(sb / "feedback" / "previous_responses" / "files")
        _checked_staging_dir(sb / "feedback" / "previous_responses" / "text")
    seed, unparsed, labels, llm_labels = [], [], [], []
    staged, used_names = {}, {}
    streams = ([(path, label, "human", sb / "feedback") for path, label in files]
               + [(path, label, "llm", sb / "feedback" / "llm") for path, label in llm_files]
               + [(path, label, "previous", sb / "feedback" / "previous_responses")
                  for path, label in previous])
    for path, label, origin, parent in streams:
        # `a/b.txt` and `a__b.txt` used to flatten to the SAME staged name, so
        # the second copy silently deleted and replaced the first (and the seed
        # still named both source paths). Keep the readable flattened name for
        # the first path and add a stable digest for a genuine collision; the
        # `staged` map is recorded in the seed so the ledger check resolves a
        # source to the file that was actually staged.
        base = label.replace("/", "__")
        safe = base
        # A label is a corpus-relative path whose COMPONENTS are each legal, but
        # flattening them into one component can exceed NAME_MAX (255 bytes) and
        # shutil.copy2 then raises ENAMETOOLONG before the session starts. Bound
        # the staged component in BYTES, leaving room for the converted-text
        # ".txt" suffix, and keep a content-derived digest so two labels that
        # truncate to the same head stay distinct.
        _name_budget = 255 - len(".txt") - 24
        if len(safe.encode("utf-8")) > _name_budget:
            _digest = hashlib.sha256(label.encode("utf-8")).hexdigest()[:12]
            _head = safe.encode("utf-8")[:_name_budget - len(_digest) - 3]
            safe = _head.decode("utf-8", "ignore") + ".__" + _digest
        used = used_names.setdefault(origin, {})
        if safe in used and used[safe] != label:
            digest = hashlib.sha256(label.encode("utf-8")).hexdigest()[:8]
            safe = f"{base}.__{digest}"
            n = 2
            while safe in used and used[safe] != label:
                safe = f"{base}.__{digest}.{n}"
                n += 1
        used[safe] = label
        staged[label] = safe
        if origin == "human":
            labels.append(label)
        elif origin == "llm":
            llm_labels.append(label)
        dest = parent / "files" / safe
        if dest.is_symlink():
            # copy2 would follow the link and overwrite its target: the copy
            # target is the staging file itself, never a link (F14).
            die(f"refusing to stage feedback into {dest}: it is a symlink (a staged "
                f"feedback file must be a real file inside the run sandbox)")
        if dest.exists():
            # A read-only source (a chmod a-w evidence file) was copied with its
            # mode in a previous partial materialization: replace the stale copy
            # instead of failing on the permission bits.
            with contextlib.suppress(OSError):
                make_writable(dest)
            with contextlib.suppress(OSError):
                dest.unlink()
        shutil.copy2(path, dest)
        text, note = feedback_text_of(path)
        if text.strip():
            # Agent-writable retry target: atomic replace, never a write
            # through a planted symlink (F28).
            write_text_atomic(parent / "text" / (safe + ".txt"), text)
            if origin != "previous":
                for row in seed_concern_candidates(text):
                    seed.append(dict(row, source=label, origin=origin,
                                     seed_id=f"S{len(seed) + 1:03d}"))
        else:
            # Restaging a label with an empty/unreadable replacement must not
            # leave the PREVIOUS conversion behind: the quote validator resolves
            # a label to feedback/text/<safe>.txt, so a stale copy would let a
            # superseded letter's quote support the new ledger.
            with contextlib.suppress(OSError):
                (parent / "text" / (safe + ".txt")).unlink()
            unparsed.append(f"{label}: {note or 'no text extracted'}")
    original_submission = _stage_original_submission(ctx, sb)
    write_json_atomic(sb / "feedback" / "CONCERN_SEED.json",
                      {"files": labels, "llm_files": llm_labels,
                       "staged": staged,
                       "candidates": seed, "unparsed": unparsed,
                       "previous_responses": [label for _p, label in previous],
                       "original_submission": original_submission,
                       "journal_from": str((ctx.cfg or {}).get("journal_feedback_from") or ""),
                       "target_journal": str((ctx.cfg or {}).get("journal") or "")})
    if unparsed:
        write_text_atomic(sb / "feedback" / "unparsed.txt",
                          "\n".join(unparsed) + "\n")
    return seed


JOURNAL_LEDGER_SCHEMA = """{
  "journal_from": "<the journal the feedback came from>",
  "target_journal": "<the journal this revision is for>",
  "mode": "<transfer|resubmit|major|minor|llm>",
  "source_files": ["<the feedback file names you read>"],
  "concerns": [
    {"id": "R1-1",
     "source": "<feedback file; separate several places with ';'>",
     "author": "Reviewer 1",
     "quote": "<verbatim, <=300 chars; it must appear in feedback/text/>",
     "summary": "<one sentence, in your own words>",
     "action": "text|analysis|new-experiment|clarification|formatting|policy|disagree",
     "manuscript_location": "<where the concern lives in base/, or null; cite the reviewer-visible original_submission/ only as context, never as the fix target>",
     "disposition": "to-fix|already-addressed|manual|not-applicable",
     "evidence_needed": "<what evidence an answer needs; empty when the text answers it>"}
  ]
}"""


def _journal_stage_base(ctx: Ctx, sb: Path, r: int) -> None:
    """base/ + non_revised/ for one journal stage (read-only copies)."""
    _require_done(ctx, rid_a1(r), "the journal revision stages read the round's base")
    ensure_copy(ctx.sandbox_of(ctx.run(rid_a1(r))) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)


def materialize_feedback(ctx: Ctx, r: int) -> dict:
    """Modality 1-2: the concern-enumeration sandbox (kind "feedback")."""
    rid = rid_feedback(r)
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    _journal_stage_base(ctx, sb, r)
    (sb / "concerns").mkdir(exist_ok=True)
    seed = _write_journal_feedback_inputs(ctx, sb)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              feedback_prompt(ctx, sb, r, seed) + note + shared_blocks()))
    rec = ctx.register(rid, "feedback", r, f"runs/{rid}", produces=rid)
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True),
                              "feedback": hash_manifest(sb / "feedback",
                                                        follow_dir_links=True)}
    rec["feedback_files"] = [label for _p, label in journal_feedback_files(ctx)]
    rec["llm_feedback_files"] = [label for _p, label in journal_llm_feedback_files(ctx)]
    rec["original_submission"] = (read_json(sb / "feedback" / "CONCERN_SEED.json",
                                            revive=False, lenient=True) or {}).get(
        "original_submission") or {"present": False}
    return rec


def materialize_concerns(ctx: Ctx, r: int) -> dict:
    """Modalities 3-4: the scoped concern ledger + finding list (kind "concerns")."""
    rid = rid_concerns(r)
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    _journal_stage_base(ctx, sb, r)
    (sb / "concerns").mkdir(exist_ok=True)
    (sb / GUIDED_REVIEW_DIR).mkdir(exist_ok=True)
    (sb / GUIDED_REVIEW_DIR / "artifacts").mkdir(parents=True, exist_ok=True)
    seed = _write_journal_feedback_inputs(ctx, sb)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              concerns_prompt(ctx, sb, r, seed) + note + shared_blocks()))
    rec = ctx.register(rid, "concerns", r, f"runs/{rid}", produces=rid)
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR, follow_dir_links=True),
                              "feedback": hash_manifest(sb / "feedback",
                                                        follow_dir_links=True)}
    rec["feedback_files"] = [label for _p, label in journal_feedback_files(ctx)]
    rec["llm_feedback_files"] = [label for _p, label in journal_llm_feedback_files(ctx)]
    rec["original_submission"] = (read_json(sb / "feedback" / "CONCERN_SEED.json",
                                            revive=False, lenient=True) or {}).get(
        "original_submission") or {"present": False}
    return rec


def _response_file_text(path: Path):
    """Extracted text of one package file, or None when the format is not read."""
    if not path.is_file():
        return None
    ext = path.suffix.lower()
    if ext in (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst", ".csv",
               # The analysis-code area is a legal citation source when the
               # submission ships it (`--submit-code on`); refusing these made
               # every code change's quoted span UNVERIFIED (a fail-closed false
               # positive introduced by F100's tightening).
               ".py", ".r", ".sh", ".jl", ".m", ".json", ".yaml", ".yml",
               ".toml", ".sql", ".do", ".ipynb"):
        text = read_text_bounded(path)
        return text
    if ext == ".docx":
        paras = _docx_paragraphs(path)
        return "\n".join(paras or ()) if paras else None
    return None


_RESPONSE_LOCATION_SKIP_RE = re.compile(
    r"(?i)^(?:whole|entire)\s+(?:file|document)$|^(?:file|n/?a|none)$|"
    r"^(?:throughout|multiple\s+sections|various\s+sections|entire\s+manuscript)$|"
    r"^(?:p|pp|page|pages|line|lines|row|rows|para(?:graph)?|§)\.?\s*\d")
# A location must name a section/scope, not a common function word or the file
# itself. The old gate accepted ANY string that occurred somewhere in the file,
# so `location: "the"` passed, and a bare `paper.md` was explicitly skipped:
# neither proves a section-level placement, and an invented locator in that
# spelling survived the binding check.
_RESPONSE_GENERIC_LOCATION_RE = re.compile(
    r"(?i)^(?:the|a|an|this|that|these|those|it|its|file|document|text|manuscript|"
    r"paper|section|paragraph|para|content|work|stuff|above|below|same|here|there|"
    r"elsewhere)$")
_RESPONSE_FILENAME_LOCATION_RE = re.compile(
    r"(?i)^[\w./-]+\.(?:md|markdown|txt|tex|ltx|rst|csv|docx|xlsx|pdf)$")
# A `file.ext:<digits>` locator names a LINE, not a bare filename: the response
# map's schema spells `"location": "<section/line>"`, and the pre-F016 skip
# accepted this shape. It stays verifiable (the file field plus the line number)
# exactly like `line 42`, but only for the file the change is actually in.
_RESPONSE_FILE_LINE_LOCATION_RE = re.compile(
    r"(?i)^([\w./-]+\.(?:md|markdown|txt|tex|ltx|rst|csv|docx|xlsx|pdf)):(\d+)$")


def _response_same_file(named: str, rel: str) -> bool:
    """True when a location's file path names the response row's own file.

    The `target/` sandbox prefix is optional, and a BARE filename is a harmless
    spelling of the same document. A locator that spells a DIRECTORY, however,
    must name the row's own package-relative path: comparing basenames let
    `b/main.md:12` stand in for a change whose file is `a/main.md` (F214).
    """
    def _norm(value):
        parts = [p for p in str(value or "").replace("\\", "/").strip().split("/")
                 if p and p != "."]
        return "/".join(parts).lower()
    a, b = _norm(named), _norm(rel)
    if not a or not b:
        return False
    if a == b:
        return True
    for prefix in ("target/", "./"):
        if a.startswith(prefix) and a[len(prefix):] == b:
            return True
        if b.startswith(prefix) and b[len(prefix):] == a:
            return True
    a_dir, _sep, a_base = a.rpartition("/")
    b_dir, _sep, b_base = b.rpartition("/")
    return bool(not a_dir and a_base == b_base)


# A response location must name a SECTION, not merely a word that happens to
# occur in a body sentence. `cohort` and `value` used to pass because the old
# check was `tnorm.lower().find(anchor)`: a substring test, not a heading test.
# Resolve the anchor against the document's own headings instead.
_RESPONSE_MD_HEADING_RE = re.compile(
    r"(?m)^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$")
_RESPONSE_TEX_HEADING_RE = re.compile(
    r"(?m)^[ \t]*\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?"
    r"[ \t]*\{([^{}\n]*)\}")
_RESPONSE_SETEXT_HEADING_RE = re.compile(
    r"(?m)^([^\n#|].*?)[ \t]*\n[ \t]*(?:=+|-+)[ \t]*$")
# A caption/legend line is a declared location the response schema explicitly
# allows ("Figure 3 legend"), but it is not a Markdown heading. Recognise the
# caption's own label so that fix keeps working without accepting body words.
_RESPONSE_CAPTION_HEADING_RE = re.compile(
    r"(?im)^[ \t]*((?:figure|fig\.?|table|scheme|box|chart)[ \t]+[A-Z]?\d+[A-Za-z]?)"
    r"[.:)]?(?:[ \t]|$)")


def _response_norm_position(raw: str, pos: int) -> int:
    """Index in `normalized(raw)` of the text that starts at raw offset `pos`."""
    prefix = str(raw or "")[:max(0, pos)]
    norm = " ".join(prefix.split())
    if not norm:
        return 0
    # A separator is inserted before the next word when the prefix ends in
    # whitespace; outside that case the next character continues the word.
    return len(norm) + (1 if prefix and prefix[-1].isspace() else 0)


def _response_headings(text: str, rel: str) -> list:
    """[(heading text, normalized start)] for the headings the file declares.

    Markdown ATX/Setext headings and LaTeX section commands are recognised. For
    formats whose extraction carries no markup (DOCX, plain text) a short
    standalone line is the heading: a body word inside a sentence still does
    not resolve, which is the F016 defect this check closes.
    """
    entries = []
    for m in _RESPONSE_MD_HEADING_RE.finditer(text):
        entries.append((m.group(1), _response_norm_position(text, m.start(1))))
    for m in _RESPONSE_TEX_HEADING_RE.finditer(text):
        entries.append((m.group(1), _response_norm_position(text, m.start(1))))
    for m in _RESPONSE_SETEXT_HEADING_RE.finditer(text):
        entries.append((m.group(1), _response_norm_position(text, m.start(1))))
    for m in _RESPONSE_CAPTION_HEADING_RE.finditer(text):
        entries.append((m.group(1), _response_norm_position(text, m.start(1))))
    if Path(rel).suffix.lower() in (".docx", ".txt", ".rst"):
        offset = 0
        for line in text.splitlines(keepends=True):
            label = line.strip()
            if (label and len(label) <= 80
                    and not label.endswith((".", "!", "?", ":", ";", ","))):
                entries.append((label, _response_norm_position(text, offset)))
            offset += len(line)
    return entries


def _response_heading_hits(text: str, rel: str, candidates: list) -> list:
    """[(candidate, normalized heading start)] for anchors that name a heading."""
    heads = _response_headings(text, rel)
    hits = []
    for candidate in candidates:
        c = " ".join(str(candidate or "").split()).strip()
        if not c:
            continue
        pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(c)
                         + r"(?![A-Za-z0-9])", re.I)
        for heading, start in heads:
            if pat.search(" ".join(str(heading or "").split())):
                hits.append((candidate, start))
                break
    return hits


def _response_location_problem(cid: str, rel: str, location, before, after,
                               ptext, ttext):
    """Why a change's `location` does not resolve to a section of its file, or None.

    The span check proves the two strings exist SOMEWHERE in the two packages;
    without this check an invented locator (`Appendix 9`) passed. The anchor is
    the location's section/scope name (its first comma/colon-separated chunk,
    with a trailing page/line/paragraph qualifier removed). When the package
    text is readable, the anchor must occur in the target's text and the quoted
    `after` span must occur at or after it; a span that occurs only before the
    anchor is reported. The `before` span is bound the same way when the
    pre-revision package is available. Page/line/row-only locators and an
    explicit `whole file` are skipped: the file field plus the span checks are
    their verifiable content, and a rendered page number is not in extracted
    text.
    """
    loc = " ".join(str(location or "").split()).strip().strip("\"'“”‘’")
    if not loc:
        return None
    _file_line = _RESPONSE_FILE_LINE_LOCATION_RE.match(loc)
    if _file_line:
        if _response_same_file(_file_line.group(1), rel):
            return None
        return (f"response row {cid!r}: the change to {rel!r} names location "
                f"{loc!r}, whose file is not this row's file; name the real "
                f"section (or a page/line locator in this file)")
    if _RESPONSE_LOCATION_SKIP_RE.match(loc):
        return None
    # F161: `Results (page 7)` is as legal a locator as `Results, page 7` and
    # `Results p. 7`, but the parenthesised qualifier survived into the anchor
    # and the section name then did not resolve. Drop it before the anchor is
    # parsed (the comma inside `(page 7, line 3)` would truncate the anchor, so
    # this must happen before the first-comma split).
    _loc_no_pages = re.sub(
        r"(?i)\s*\(\s*(?:see\s+)?(?:p|pp|page|line|paragraph|para)\.?\s*\d+[^)]*\)\s*$",
        "", loc).strip()
    anchor = re.split(r"[,;:—–]|\s+-\s+", _loc_no_pages, 1)[0].strip()
    anchor = re.sub(r"(?i)\s+(?:p|pp|page|line|paragraph|para)\.?\s*\d+.*$",
                    "", anchor).strip()
    if not anchor:
        return None
    if _RESPONSE_GENERIC_LOCATION_RE.match(anchor) \
            or _RESPONSE_FILENAME_LOCATION_RE.match(anchor):
        return (f"response row {cid!r}: the change to {rel!r} names location "
                f"{loc!r}, which is not a section/scope of the revised file; name "
                f"the real section (or a page/line locator)")
    candidates = [anchor]
    m = re.match(r"(?i)^(?:section|subsection|chapter)\s+(.+)$", anchor)
    if m:
        candidates.append(m.group(1).strip())
    m = re.match(r"(?i)^(.+?)\s+(?:legend|caption|note|footnote)$", anchor)
    if m:
        candidates.append(m.group(1).strip())
    normalized = lambda x: " ".join(str(x or "").split()).strip().strip("\"'“”‘’")
    if ttext is not None:
        tnorm = normalized(ttext)
        found = _response_heading_hits(ttext, rel, candidates)
        if not found:
            return (f"response row {cid!r}: the change to {rel!r} names location "
                    f"{loc!r}, which does not resolve to a section/heading of the revised "
                    f"file; name the real section (or a page/line locator)")
        _c, i = found[-1]
        if after:
            j = tnorm.find(after, i)
            if j < 0 and after in tnorm:
                return (f"response row {cid!r}: the `after` span of the change to {rel!r} "
                        f"occurs BEFORE the named location {loc!r}; quote the text at the "
                        f"location the letter claims")
    if before and ptext is not None:
        pnorm = normalized(ptext)
        found = _response_heading_hits(ptext, rel, candidates)
        if found:
            _c, i = found[-1]
            j = pnorm.find(before, i)
            if j < 0 and before in pnorm:
                return (f"response row {cid!r}: the `before` span of the change to {rel!r} "
                        f"occurs BEFORE the named location {loc!r} in the pre-revision "
                        f"package; quote the text at the location the letter claims")
    return None


def _response_change_span_problems(sb: Path, target: Path, rows: list) -> list:
    """Verify each change's quoted before/after against the two packages.

    `before` must occur (whitespace-normalised) in `previous_package/<file>` when
    that pre-revision package is staged; `after` must occur in the target file.
    The `after` check does not depend on the `before` check: when the pre-revision
    package is unavailable the `before` span cannot be verified, but the revised
    text is still present in `target/` and must be quoted exactly. Short values
    are checked too: a claimed `50 mM -> 25 mM` edit is still a claim about the
    document, not a label. Binary formats the extractor cannot read are skipped
    rather than guessed at, and an edit whose two sides are identical changed
    nothing. This is the binding
    the map schema promised and no validator performed: a real path with invented
    hunk contents used to pass an addressed response (PR151-036).
    """
    problems = []
    prev = sb / "previous_package"
    prev_available = prev.is_dir()
    norm = lambda x: " ".join(str(x or "").split()).strip().strip("\"'“”‘’")
    ptexts, ttexts = {}, {}
    for row in rows:
        cid = str(row.get("id") or "")
        for c in row.get("changes") or ():
            if not isinstance(c, dict):
                continue
            op = str(c.get("operation") or "edit").strip().lower()
            if op == "remove":
                # A whole-file removal's `before` is the preimage (or a named
                # role/content) and `after` is empty; the old `continue` below
                # read neither, so a remove row could carry no preimage at all
                # (F031).
                _loc = str(c.get("location") or "").strip()
                if (not str(c.get("before") or "").strip()
                        and not re.search(r"(?i)\b(?:whole|entire|full)\s+file\b|"
                                          r"\bwhole\b", _loc)):
                    problems.append(
                        f"response row {cid!r}: the `remove` change to "
                        f"{str(c.get('file') or '').strip()!r} has no `before` (quote the "
                        f"deleted file's preimage or name its role/content)")
                if str(c.get("after") or "").strip():
                    problems.append(
                        f"response row {cid!r}: the `remove` change to "
                        f"{str(c.get('file') or '').strip()!r} carries a non-empty `after`; "
                        f"a whole-file deletion has no post-image")
                # The quoted preimage must OCCUR in the pre-revision package:
                # the remove branch used to skip the span verification entirely,
                # so an invented deletion passage passed (F11).
                _rf = str(c.get("file") or "").strip()
                _rbefore = norm(c.get("before"))
                if _rbefore and _rf:
                    if (Path(_rf).is_absolute() or ".." in Path(_rf).parts
                            or not is_within(prev / _rf, prev)):
                        problems.append(
                            f"response row {cid!r}: the `remove` change file {_rf!r} "
                            f"resolves outside the pre-revision package")
                    elif prev_available:
                        if _rf not in ptexts:
                            ptexts[_rf] = _response_file_text(prev / _rf)
                        _rptext = ptexts[_rf]
                        # A role/content description of the removed file is the
                        # documented alternative to a verbatim preimage (R02); a
                        # non-text preimage (figure/PDF) cannot be span-checked
                        # at all. Only a quote-like `before` is occurrence-tested
                        # so an invented passage is still refused (F11).
                        # Only a SHORT role/content phrase is the documented
                        # alternative ("Methods section", "cover letter"). An
                        # unanchored tail match accepted any invented sentence
                        # ending in a role word (F062).
                        _role_words = _rbefore.split()
                        _role_form = (len(_role_words) <= 6
                                      and not re.search(r"[!?;:]",
                                                        _rbefore.rstrip(".!?"))
                                      and bool(re.search(
                                          r"(?i)\b(?:section|subsection|chapter|"
                                          r"appendix|figure|table|file|document|"
                                          r"paragraph|page|supplement|supplementary|"
                                          r"abstract|methods|results|discussion|"
                                          r"conclusion|introduction|caption|legend|"
                                          r"note|footnote|bibliography|references|"
                                          r"acknowledg\w*|title\s+page|cover\s+letter)"
                                          r"\s*[.!]?$", _rbefore)))
                        if (_rptext is not None and not _role_form
                                and _rbefore not in norm(_rptext)):
                            problems.append(
                                f"response row {cid!r}: the `remove` change's `before` span "
                                f"is not present in previous_package/{_rf}; quote the deleted "
                                f"file's preimage verbatim")
            if op != "edit" and not str(c.get("location") or "").strip():
                # Every change entry names WHERE, including a whole-file
                # `remove`: the letter's `**Changes:**` line is
                # `<file:location>` and the map schema carries the cell (F138).
                problems.append(
                    f"response row {cid!r}: the change to "
                    f"{str(c.get('file') or '').strip()!r} names no `location`; the "
                    f"claimed change must be locatable in the document it changes")
            if op != "edit":
                continue
            f = str(c.get("file") or "").strip()
            if not f:
                continue
            # Enforce package containment BEFORE the file is opened: the
            # postcheck that reports an absolute/`..` path runs later, so an
            # agent-chosen value used to be read from anywhere on the machine.
            if Path(f).is_absolute() or ".." in Path(f).parts:
                problems.append(
                    f"response row {cid!r}: change file {f!r} is not a "
                    f"package-relative path (absolute and parent-relative paths "
                    f"can leave the package)")
                continue
            if not is_within(target / f, target) \
                    or (prev_available and not is_within(prev / f, prev)):
                problems.append(
                    f"response row {cid!r}: change file {f!r} resolves outside "
                    f"the package (a symlink or parent-relative path)")
                continue
            before, after = norm(c.get("before")), norm(c.get("after"))
            if not before and not after:
                # An `edit` with no pre-image AND no post-image proves only that
                # the file exists: a side may be omitted only for a pure
                # insertion/deletion, never both (F134).
                problems.append(
                    f"response row {cid!r}: the change to {f!r} quotes neither a `before` "
                    f"nor an `after` span; an edit must show the revised wording (omit a "
                    f"side only for a pure insertion or deletion)")
            if not str(c.get("location") or "").strip():
                problems.append(
                    f"response row {cid!r}: the change to {f!r} names no `location`; the "
                    f"claimed edit must be locatable in the document it changes")
            if f not in ptexts:
                ptexts[f] = _response_file_text(prev / f) if prev_available else None
            if f not in ttexts:
                ttexts[f] = _response_file_text(target / f)
            ptext, ttext = ptexts[f], ttexts[f]
            _loc_problem = _response_location_problem(
                cid, f, c.get("location"), before, after, ptext, ttext)
            if _loc_problem:
                problems.append(_loc_problem)
            if before and after and before == after:
                # An edit whose two sides are the same sentence changed nothing,
                # yet it used to pass as both the pre- and the post-image (F-033).
                problems.append(
                    f"response row {cid!r}: the change to {f!r} quotes the SAME text as "
                    f"`before` and `after`; an edit must show the revised wording (a concern "
                    f"with no text change is `already-addressed`, `planned` or `manual`)")
            # A short value (`50 mM`, a p-value, a cohort label) is still a claimed
            # edit, not an unverifiable label: checking only four-plus-word spans
            # let an invented `50 mM -> 25 mM` pair pass (F-032). Presence is
            # required wherever the corresponding package is available.
            if before and prev_available:
                if ptext is None and not (prev / f).is_file():
                    problems.append(
                        f"response row {cid!r}: previous_package/{f} is missing, so the "
                        f"claimed `before` pre-image cannot be verified; quote a file the "
                        f"pre-revision package actually carries")
                elif ptext is None:
                    # The file exists but its bytes carry no extractable text
                    # (PDF/legacy/corrupt container, unreadable DOCX). Skipping
                    # the check made every claimed span in such a file a silent
                    # pass (F100); an unverifiable claim must fail closed.
                    problems.append(
                        f"response row {cid!r}: previous_package/{f} exists but its text "
                        f"cannot be read by this check ({Path(f).suffix or 'no suffix'}), so "
                        f"the claimed `before` pre-image is UNVERIFIED; put the edit in a text "
                        f"container or record the concern as `manual` with the unverifiable "
                        f"format named")
                elif before not in norm(ptext):
                    problems.append(
                        f"response row {cid!r}: the change's `before` span is not present in "
                        f"previous_package/{f}; quote the pre-revision text verbatim (no "
                        f"ellipsis, no summary)")
            if ttext is None and (before or after) and (target / f).is_file():
                # Symmetric fail-closed: an unreadable target file used to make
                # the location anchor and both span tests no-ops (F100).
                problems.append(
                    f"response row {cid!r}: target/{f} exists but its text cannot be read by "
                    f"this check ({Path(f).suffix or 'no suffix'}), so the change's quoted "
                    f"span and location are UNVERIFIED; put the edit in a text container or "
                    f"record the concern as `manual` with the unverifiable format named")
            if after:
                if ttext is not None and after not in norm(ttext):
                    problems.append(
                        f"response row {cid!r}: the change's `after` span is not present in "
                        f"target/{f}; quote the revised text verbatim (no ellipsis, no "
                        f"summary)")
            if before and not after and ttext is not None and before in norm(ttext):
                # A pure deletion (`after` empty) was only checked against
                # previous_package: nothing verified that the text was GONE, so a
                # letter could claim a removal while the sentence still shipped
                # (F098). Only the whole-file `remove` branch checked absence.
                problems.append(
                    f"response row {cid!r}: the change to {f!r} is recorded as a pure "
                    f"deletion but its `before` span is STILL PRESENT in target/{f}; quote "
                    f"the text that actually left the package (a removal that did not happen "
                    f"is not a revision)")
    return problems


def _response_preimage_dirs(ctx: Ctx, rec: dict, sb: Path) -> list:
    """Read-only pre-revision package(s) a `remove` change can be verified against.

    A whole-file deletion cannot be cited under the live target/ existence rule:
    the file is gone by design. The preimage is the package the revision started
    from (the scoped revise arm's base/) and, when the corpus carries it, the
    reviewer-visible `feedback/original_submission/`. Either is read-only
    evidence, never a change target (PR151-069).
    """
    dirs = []
    pkg = str(rec.get("package_run_id") or "").strip()
    if pkg:
        try:
            pkg_rec = ctx.run(pkg)
            if pkg_rec is not None:
                for name in ("base", "revised_prerepair"):
                    cand = ctx.sandbox_of(pkg_rec) / name
                    if cand.is_dir():
                        dirs.append(cand)
        except Exception:                                            # noqa: BLE001
            pass
    original = sb / "feedback" / "original_submission"
    if original.is_dir():
        dirs.append(original)
    return dirs


def materialize_response(ctx: Ctx, r: int, target: Path = None,
                         target_label: str = "") -> dict:
    """Modes 2-4: the response-to-reviewers sandbox (kind "response").

    `target` is the final package the letter describes: the single scoped
    revision's `revised/` for major/minor, or the pinned champion for a
    resubmit. The caller records the target in the run's provenance so `retry`
    rebuilds the same sandbox.
    """
    rid = rid_response(r)
    package_rid = None
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    src_sb = _journal_concern_source(ctx, r)
    ensure_copy(src_sb / "concerns", sb / "concerns")
    if (src_sb / "feedback").is_dir():
        ensure_copy(src_sb / "feedback", sb / "feedback")
    if (src_sb / GUIDED_REVIEW_DIR).is_dir():
        ensure_copy(src_sb / GUIDED_REVIEW_DIR, sb / GUIDED_REVIEW_DIR)
    if target is None:
        rec0 = ctx.run(rid) or {}
        tgt_rel = str(rec0.get("target_dir") or "").strip()
        if tgt_rel:
            # A recorded path is DATA: an absolute value would discard the root
            # and `../` would escape it, and this tree is COPIED into the stage
            # (F064).
            target = contained_under(ctx.root, tgt_rel)
        elif journal_is_scoped(ctx):
            rev_rec = ctx.run(rid_for_fresh(r, revise_vid(1)))
            if rev_rec is None:
                die(f"the response stage cannot be materialized: the scoped revision run "
                    f"{rid_for_fresh(r, revise_vid(1))} does not exist yet. Run the revision "
                    f"stage first (`run`).")
            package_rid = rev_rec["id"]
            target = ctx.sandbox_of(rev_rec) / REVISED_DIR
    if target is None or not target.is_dir():
        die(f"the response stage has no final package to describe (run {rid}). "
            f"This is an orchestration error -- report it with the root's state.json.")
    # ensure_copy, not "copy only when absent": a sandbox killed mid-copy left a
    # PARTIAL target/ that the old guard froze in place -- the letter was then
    # verified against a truncated package and the truncation was hashed into
    # the run's input manifest (see ensure_copy's own docstring).
    ensure_copy(target, sb / "target", exclude_top=("work",), skip_aux=True)
    # The PRE-REVISION package the response's `before` spans must come from.
    # The map's before/after were accepted as prose with no package behind them,
    # so an invented hunk passed an addressed row (PR151-036). The scoped revise
    # arm's base/ is that package; a resubmit has the reviewer-visible
    # original_submission/ instead. Read-only, never a change target.
    _prev = None
    if journal_is_scoped(ctx):
        _rev_rec = ctx.run(rid_for_fresh(r, revise_vid(1)))
        if _rev_rec is not None:
            _cand = ctx.sandbox_of(_rev_rec) / "base"
            if _cand.is_dir():
                _prev = _cand
    if _prev is None and (sb / "feedback" / "original_submission").is_dir():
        _prev = sb / "feedback" / "original_submission"
    if _prev is not None:
        ensure_copy(_prev, sb / "previous_package")
    (sb / "response").mkdir(exist_ok=True)
    ledger = journal_concern_ledger(src_sb)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              response_prompt(ctx, sb, r, target_label or target.parent.name,
                                              ledger) + note + shared_blocks()))
    if journal_is_scoped(ctx):
        _rep = ctx.run(rid_concern_repair(r))
        ledger_rid = (rid_concern_repair(r)
                      if _rep is not None and _rep.get("status") == "done"
                      else rid_concerns(r))
    else:
        ledger_rid = rid_feedback(r)
    rec = ctx.register(rid, "response", r, f"runs/{rid}", upstream_run_id=ledger_rid,
                       package_run_id=package_rid,
                       target_dir=target.relative_to(ctx.root).as_posix()
                       if is_within(target, ctx.root) else str(target))
    rec["inputs_manifest"] = {"target": hash_manifest(sb / "target"),
                              "concerns": hash_manifest(sb / "concerns")}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True)
    if (sb / "previous_package").is_dir():
        rec["inputs_manifest"]["previous_package"] = hash_manifest(sb / "previous_package")
    attach_response_plan(ctx, r, sb, rec)
    return rec
def _journal_feedback_labels(ctx: Ctx) -> list:
    return [label for _p, label in journal_feedback_files(ctx)]


def journal_feedback_origin(ctx: Ctx) -> str:
    """The human-readable source of the feedback a round answers."""
    if journal_mode_of(ctx) == JOURNAL_MODE_LLM:
        return f"the false-positive-filtered {LLM_FEEDBACK_DIR}/ review"
    return (str((ctx.cfg or {}).get("journal_feedback_from") or "").strip()
            or "the source journal")


def _journal_llm_feedback_labels(ctx: Ctx) -> list:
    return [label for _p, label in journal_llm_feedback_files(ctx)]


def _journal_seed_text(ctx: Ctx, sb: Path) -> str:
    data = read_json(sb / "feedback" / "CONCERN_SEED.json", revive=False, lenient=True) or {}
    rows = [r for r in (data.get("candidates") or []) if isinstance(r, dict)]
    if not rows:
        return "- (the mechanical split found no candidate headings; read the text yourself)"

    def _line(r: dict) -> str:
        tag = (" (LLM review, false positives pre-filtered)"
               if str(r.get("origin") or "") == "llm" else "")
        return (f"- [{str(r.get('seed_id') or '')}] [{str(r.get('source') or '')}]{tag} "
                f"{str(r.get('heading') or '')[:110]}: "
                f"{str(r.get('excerpt') or '')[:280]}")

    lines = [_line(r) for r in rows[:80]]
    if len(rows) > 80:
        # The coverage gate requires a disposition row for EVERY seed id, so the
        # prompt may not withhold the tail of the list (F131). The excerpts stay
        # capped above; the ids below the fold are named here.
        rest = ", ".join(f"[{str(r.get('seed_id') or '')}]" for r in rows[80:])
        lines.append(f"- (further seeded ids, each owed its own coverage row -- read their "
                     f"blocks in feedback/CONCERN_SEED.json): {rest}")
    return "\n".join(lines)


def feedback_prompt(ctx: Ctx, sb: Path, r: int, seed_rows: list) -> str:
    """The concern-enumeration prompt (modes 1-2)."""
    mode = journal_mode_of(ctx)
    info = JOURNAL_MODES[mode]
    labels = _journal_feedback_labels(ctx)
    llm_labels = _journal_llm_feedback_labels(ctx)
    from_j = journal_feedback_origin(ctx)
    return CONTRADICTION_RULE + f"""JOURNAL FEEDBACK — CONCERN ENUMERATION (one session; you do NOT edit any manuscript)

This run is "{mode}" (option {info['option']}: {info['label']}). The review
feedback from {from_j} — the human editors'/reviewers' comments and/or the
false-positive-filtered LLM review — has to become a
complete, enumerated concern ledger before anyone touches the manuscript.

WHAT YOU READ (all of it):
  * feedback/files/  — the original human feedback file(s), byte-for-byte (from
    the corpus's `human_review_feedback/` area, or, in an older corpus, from a
    feedback-named file under `raw_data/`):
{chr(10).join('      - ' + x for x in labels) or '      - (none)'}
  * feedback/text/   — the same files as plain text (use THIS for quoting)
  * feedback/llm/files/ — the original LLM review file(s), byte-for-byte (from
    the corpus's `llm_review_feedback/` area; present only when the corpus
    carries one):
{chr(10).join('      - ' + x for x in llm_labels) or '      - (none)'}
  * feedback/llm/text/ — the same LLM files as plain text (use THIS for quoting)
  * feedback/CONCERN_SEED.json — the pipeline's mechanical candidate split; it
    is a seed, not the answer
  * base/            — the manuscript the feedback is about (read-only)
  * feedback/original_submission/ — ONLY when the seed records
    `original_submission.present`: the manuscript version the editors/reviewers
    of {from_j} actually saw (READ-ONLY evidence)

If `feedback/CONCERN_SEED.json` lists `previous_responses`, those are the
authors' OWN earlier response-to-reviewers documents (under
`feedback/previous_responses/`): they are CONTEXT (what was promised before),
never the journal's letter. Never enumerate a previous response as a concern
and never quote it as something the reviewers said.

ABOUT `feedback/original_submission/` (when present): the reviewers wrote their
concerns against THIS earlier version, while every row's `manuscript_location`
must name where the concern lives in the CURRENT `base/`. Use the reviewer-visible
copy only to resolve what a quote refers to and to decide whether `base/` already
answers a concern. It is never the submission under revision, never a source of
text to copy, and never swept or quoted as the authors' current prose. A concern
whose target no longer exists in `base/` because it was already changed is
`already-addressed` (quote the `base/` location that answers it; cite
`original_submission/` only as context) or `not-applicable` (state why). Never
mark a concern `to-fix` with a location that exists only in
`feedback/original_submission/`.

ABOUT `feedback/llm/` (when present): this is a machine-generated review whose
FALSE POSITIVES WERE ALREADY FILTERED OUT upstream. Every remaining item is a
real concern: enumerate it like a human reviewer's demand, never dismiss it
because a model wrote it, and never re-litigate it as a false positive. If after
checking `base/` and the evidence you still believe a row is wrong, it STILL
gets its own ledger row — disposition `not-applicable` (or action `disagree`)
with the concrete rationale in `evidence_needed` — never a silent omission. Name
the LLM the file itself names as the `author` (e.g. "Claude review"); when the
file names none, use "LLM review (pre-filtered)". A demand the human letter and
the LLM review both raise is still ONE row whose `source` names both, separated
by `;` (`editor_letter.txt; llm_review.md`): every named file must be a staged
feedback file and the `quote` must appear verbatim in at least one of them.

SEED (read the real text after it):
{_journal_seed_text(ctx, sb)}

SEED COVERAGE — write `concerns/SEED_COVERAGE.md` with ONE row per seed id above:
  | seed id | concern ids | disposition |
  |---|---|---|
  | S001 | R1-1, R1-2 | enumerated |
  | S002 | — | skipped — the reviewer thanks the authors (no demand) |
Every seed id appears exactly once. `concern ids` are ledger ids (comma-separated);
a block with no demand is `skipped — <a real reason of at least three words>`. The
orchestrator refuses the run if a seeded block is missing, appears twice, is skipped
without a reason, or names a concern that does not exist.

THE LEDGER IS THE DELIVERABLE (one row per distinct concern):
  * A reviewer paragraph that raises three separate demands is three rows; the
    same demand repeated by the editor, a reviewer or the LLM review is ONE row
    whose `source` names every place it was raised, separated by `;`
    (`editor_letter.txt; reviewer_report.txt`). Every named file must be a staged
    feedback file and the `quote` must appear verbatim in at least one of them;
    name the corresponding `author`s in the `author` cell. Never merge two
    demands, never split one.
  * `quote` is VERBATIM from the feedback (<=300 chars, whitespace-normalised):
    it is checked against feedback/text/ and feedback/llm/text/, so a paraphrase fails; preserve the reviewer's typos, wrong punctuation and capitalization (never "fix" the quote).
  * `id` is stable and human-usable: `ED-<k>` for editor/decision points,
    `R<n>-<k>` for reviewer n (R1-3 = reviewer 1, third point).
  * `action` says what answering it demands: text | analysis | new-experiment |
    clarification | formatting | policy | disagree.
  * `disposition`: to-fix (the manuscript must change) | already-addressed
    (base/ already answers it — name and quote the BASE/ location, never
    `feedback/original_submission/`) | manual (needs the authors: a new
    experiment or a judgement call) | not-applicable (say why in
    evidence_needed).
  * Never invent a concern, never soften or sharpen one, never drop a repeat.

WRITE:
  * concerns/JF_concerns.json — the ledger:
{JOURNAL_LEDGER_SCHEMA}
  * concerns/JF_concerns.md — the same rows as a markdown table
    (id | source | author | action | disposition | quote | summary | location)
  * Do NOT write guided_review/, do NOT edit base/, non_revised/ or feedback/, and do
    not write any other directory.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "feedback", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step, AFTER the pre-flight below.
{selfcheck_block("feedback", sb.name, int(r), sb)}
"""


def concerns_prompt(ctx: Ctx, sb: Path, r: int, seed_rows: list) -> str:
    """The scoped concern-enumeration + finding-list prompt (modes 3-4)."""
    mode = journal_mode_of(ctx)
    info = JOURNAL_MODES[mode]
    labels = _journal_feedback_labels(ctx)
    llm_labels = _journal_llm_feedback_labels(ctx)
    from_j = journal_feedback_origin(ctx)
    return CONTRADICTION_RULE + f"""JOURNAL FEEDBACK — {mode.upper()} REVISION RECONCILIATION (one session; NO edits)

This run REPLACES the general review of a {mode} revision (option
{info['option']}: {info['label']}). The review feedback of
{from_j} — the human editors'/reviewers' comments (a concern-scoped
major/minor revision admits HUMAN feedback only) — requires an answer to every
point, and the manuscript may change ONLY where a concern requires it. Deliver
the concern ledger AND the finding list the single revision session follows.

WHAT YOU READ (all of it):
  * feedback/files/  — the original human feedback file(s), byte-for-byte (from
    the corpus's `human_review_feedback/` area, or, in an older corpus, from a
    feedback-named file under `raw_data/`):
{chr(10).join('      - ' + x for x in labels) or '      - (none)'}
  * feedback/text/   — the same files as plain text (use THIS for quoting)
  * feedback/llm/files/ — the original LLM review file(s), byte-for-byte (from
    the corpus's `llm_review_feedback/` area; present only when the corpus
    carries one):
{chr(10).join('      - ' + x for x in llm_labels) or '      - (none)'}
  * feedback/llm/text/ — the same LLM files as plain text (use THIS for quoting)
  * feedback/CONCERN_SEED.json — the pipeline's mechanical candidate split
  * base/            — the manuscript under revision (read-only)
  * feedback/original_submission/ — ONLY when the seed records
    `original_submission.present`: the manuscript version the editors/reviewers
    of {from_j} actually saw (READ-ONLY evidence)

If `feedback/CONCERN_SEED.json` lists `previous_responses`, those are the
authors' OWN earlier response documents (under `feedback/previous_responses/`):
context for what was promised, never a concern and never a reviewer quote.

When `feedback/original_submission/` is present, the reviewers wrote against
THAT version while every finding and every `manuscript_location` must name the
CURRENT `base/`. Use the reviewer-visible copy only to resolve a quote and to
decide whether `base/` already answers a concern; never edit it, never copy its
text, and never quote it as the authors' current prose.

When `feedback/llm/` is present AND this mode admits the LLM stream
(transfer/resubmit/`llm` — never major/minor), its false positives were ALREADY
filtered out upstream: every remaining item is a real concern with the same
standing as a human reviewer's point. A major/minor revision stages no
`feedback/llm/` and may NOT enumerate one: `llm_review_feedback/` is not a
concern source for a concern-scoped revision. Name
the LLM the file itself names as `author`, else "LLM review (pre-filtered)"; a
demand the letter and the LLM review both raise is ONE row naming both sources,
separated by `;` (`editor_letter.txt; llm_review.md`), with the quote verbatim in
at least one of them.

SEED (read the real text after it):
{_journal_seed_text(ctx, sb)}

SEED COVERAGE — write `concerns/SEED_COVERAGE.md` with ONE row per seed id above:
  | seed id | concern ids | disposition |
  |---|---|---|
  | S001 | R1-1, R1-2 | enumerated |
  | S002 | — | skipped — the reviewer thanks the authors (no demand) |
Every seed id appears exactly once. `concern ids` are ledger ids (comma-separated);
a block with no demand is `skipped — <a real reason of at least three words>`. The
orchestrator refuses the run if a seeded block is missing, appears twice, is skipped
without a reason, or names a concern that does not exist.

THE LEDGER (one row per distinct concern; same shape as modes 1-2):
{JOURNAL_LEDGER_SCHEMA}
Write the ledger to BOTH canonical paths (the same rows):
  * concerns/JF_concerns.json — the machine-readable ledger every later journal stage reads;
    the postcheck fails the run when it is missing.
  * concerns/JF_concerns.md — the same rows as a markdown table
    (id | source | author | action | disposition | quote | summary | location).
`disposition` for a scoped revision:
  * to-fix             the manuscript must change; becomes ONE finding
  * already-addressed  quote the base/ location that already answers it (never
                       `feedback/original_submission/`, which is only context)
  * manual             needs the authors (new experiment / judgement call);
                       becomes ONE finding with status "unresolvable"
  * not-applicable     say why; no finding

THE FINDING LIST (the revision session consumes it):
  * guided_review/findings.json — {{"submission_dir": "base", "findings": [ ... ],
    "coverage": [ ... ]}} with ONE finding per concern whose disposition is
    to-fix or manual, and NO other findings (a scoped revision does not fix
    what the reviewers did not raise):
      id          the concern id        location  "<file:section/line in base/>"
      category    0                     check     "JF"
      severity    "Critical"|"Major"|"Minor"
      evidence    the verbatim reviewer quote
      explanation what the revision must change (or why it is manual)
      status      "resolvable" (to-fix) | "unresolvable" (manual)
      concern     the concern id
  * When the corpus carries the false-positive-filtered LLM review
    (`feedback/llm/`), add one `coverage` row with `check`: "LLM-pre-filter" for
    the upstream pre-filter: name it and list the classes it dropped as
    `gap: <classes>` (or `cannot identify` when it published no such list),
    never a clean result.
  * The scoped review covers ONLY the admitted concerns: add one `coverage` row
    with `check`: "scope" naming that scope and listing the classes it excludes
    as `gap: <classes>` (or `cannot identify` when the material does not let you
    name them), not a clean result. A bare "gap" is not coverage.
  * guided_review/artifacts/JF_concerns.md — a copy of that ledger table for the review
    artifacts (the canonical copy is `concerns/JF_concerns.md`).
  * guided_review/findings.md — the findings in the review's markdown shape.
  * Do NOT edit base/ or the feedback; do not write revised/ here.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "concerns", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step, AFTER the pre-flight below.
{selfcheck_block("concerns", sb.name, int(r), sb)}
"""


def response_prompt(ctx: Ctx, sb: Path, r: int, target_label: str,
                    concern_ledger: dict) -> str:
    """The response-to-reviewers prompt (modes 2-4; option 1 writes no letter)."""
    mode = journal_mode_of(ctx)
    info = JOURNAL_MODES[mode]
    from_j = str((ctx.cfg or {}).get("journal_feedback_from") or "").strip()
    to_j = str((ctx.cfg or {}).get("journal") or "").strip()
    ids = [str(c.get("id") or "") for c in (concern_ledger.get("concerns") or [])
           if isinstance(c, dict)]
    # The analysis code is not part of the submission by default: the letter is
    # a to-be-submitted file, so it must not refer into `code/`. With
    # `submit_code: on` the area ships and a citation is legitimate.
    code_rule = ((f"  * `{CODE_DIR}/` ships with this submission (`submit_code: on`): a "
                  f"`{CODE_DIR}/` path is citeable exactly like any other package file;\n"
                  if submit_code_of(ctx) else
                  f"  * `{CODE_DIR}/` is NOT part of the submission (the analysis code is not "
                  f"submitted in this root): never cite a `{CODE_DIR}/` path in "
                  f"`changes`/`new_data` -- the letter is a to-be-submitted file and must not "
                  f"refer into the code directory. Describe a code change in the response "
                  f"sentence instead, and cite the submission document (Methods/text/legend) "
                  f"that carries it;\n")
                 + f"  * `README*.md` / `README*.txt` files are NEVER submitted (the author's "
                   f"own documentation, dropped from the package like `{CODE_DIR}/`): never "
                   f"cite one in `changes`/`new_data`;\n")
    return CONTRADICTION_RULE + f"""RESPONSE TO REVIEWERS (the point-by-point letter; you do NOT edit the manuscript)

Revision mode: {mode} (option {info['option']}: {info['label']}).
Feedback from: {(from_j or '(the source journal)')}. Target journal:
{(to_j or '(the target journal)')}.

WHAT YOU READ:
  * target/   — the FINAL package ({target_label}); every change you claim must
    exist here. revision_report.json and DIFF_LEDGER.md name what changed and
    where — use them, never your memory.
{_response_plan_note()}
  * previous_package/ — when present, the READ-ONLY package the revision started
    from (the scoped revision's base/, or the reviewer-visible original
    submission for a resubmit). Use it ONLY to check a `before` span; it is not
    the current submission, never a `changes` target, and never quoted as the
    authors' current prose.
  * concerns/JF_concerns.json — the concern ledger; the letter covers EVERY id
    exactly once: {', '.join(ids) if ids else '(none)'}
  * feedback/text/ — the reviewers' own wording (quote verbatim; never invent a
    reviewer or a sentence).
  * feedback/llm/text/ — the LLM review's own wording, when the corpus carries a
    pre-filtered LLM review (same rule: quote verbatim, never invent a sentence).
  * feedback/ORIGINAL_SUBMISSION.md (and feedback/original_submission/, when it
    is present) — EVIDENCE ONLY: the manuscript version the previous journal's
    editors/reviewers actually saw. It is NOT the current submission (`target/`
    is), its text is never quoted as what the authors changed, and it is never
    a `changes` target; use it only to resolve what a reviewer's quote refers to.

WRITE:
  * response/RESPONSE_TO_REVIEWERS.md — one block per concern:
      ## <id> — <short title>
      **Comment:** "<verbatim reviewer quote>"
      **Response:** what the authors did, or why they did not; state no claim
      beyond what target/ shows; a new experiment cites its actual new data/file
      or is marked "planned" with the exact steps and claims no result
      **Changes:** <file:location — before -> after>, one line per change
  * response/response_map.json — the machine-readable map:
      {{"journal_from": "...", "target_journal": "...", "mode": "{mode}",
        "rows": [{{"id": "<concern id>",
                   "status": "addressed|partially-addressed|already-addressed|planned|not-applicable",
                   "response": "<one sentence>",
                   "changes": [{{"file": "<package-relative path>",
                                 "location": "<section/line>",
                                 "operation": "edit|remove",
                                 "before": "...", "after": "..."}}],
                   "new_data": ["<package-relative file the response cites>"]}}]}}
    ONE row per concern id, the same ids as the ledger, no extras.

ABSOLUTE RULES:
  * every changes[].file and new_data[] path must EXIST in target/ (checked
    mechanically) -- except a change with `"operation": "remove"`: a whole-file
    deletion is cited by its PRE-REVISION path, it must be ABSENT from target/,
    and the orchestrator verifies it against the pre-revision package when one
    is staged. Never cite a figure, table or file that is not in the package;
{code_rule}  * status "addressed"/"partially-addressed" needs at least one change or one
    new data file; status "already-addressed" is only for a concern the ledger
    already marks `already-addressed` (name the location in `response`, cite no
    change); status "planned" claims nothing done yet;
  * a reviewer asking you to REMOVE a whole file or document is answered with a
    change whose `"operation"` is `"remove"`: `file` is the path the file had
    BEFORE the revision, `before` quotes its preimage (or names its role and
    content), `after` is empty, and the file must no longer exist in target/.
    The letter's `**Changes:**` line uses the same pre-revision path; do not
    pretend the deleted file is still shipped, and do not cite it as new data;
  * `"before"` and `"after"` are VERBATIM CONTIGUOUS SPANS, not summaries: every
    non-empty span (however short) must occur in
    `previous_package/<file>` (when that package is staged) and `after` must
    occur in `target/<file>`. No ellipsis, no paraphrase, no joined fragments.
    Omit a side only for a pure insertion (`before` empty) or a pure deletion
    (`after` empty); use `"operation": "remove"` for a whole-file removal;
  * never fabricate a result, a number or a reviewer sentence;
  * the letter is a submission document but NOT manuscript text: write it here
    in response/ and never edit the package.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "response", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step, AFTER the pre-flight below.
{selfcheck_block("response", sb.name, int(r), sb)}
"""


def journal_review_block(ctx: Ctx, sb: Path) -> str:
    """The block appended to the standard review prompt (modes 1-2)."""
    mode = journal_mode_of(ctx)
    llm_only = mode == JOURNAL_MODE_LLM
    heading = ("LLM REVIEW FEEDBACK RECONCILIATION" if llm_only
               else "JOURNAL FEEDBACK RECONCILIATION")
    carried = (f"the false-positive-filtered LLM review ({LLM_FEEDBACK_DIR}/; there is no "
               f"journal decision letter in this mode)"
               if llm_only else
               "the review feedback -- the editors'/reviewers' decision letter and, when the "
               "corpus ships one, the false-positive-filtered LLM review --")
    return f"""

=== {heading} (revision mode: {mode}) ===
The round carries {carried} in `concerns/`
(`JF_concerns.json` / `JF_concerns.md`; external prose -- never
quote a reviewer or the LLM review as if the authors wrote it). Every concern
has the same standing, whatever its source. Beyond the normal sweep:
  * reconcile EVERY concern id in the ledger and write
    `guided_review/concerns_reconciled.json` with one row per id:
    {{"id": "...", "status": "finding|already-addressed|manual|not-applicable",
      "finding": "<finding id or null>", "location": "<base/ file:where>",
      "rationale": "<one sentence>"}};
  * a concern base/ does not answer is a FINDING with `check: "JF"`,
    `concern: "<id>"`, id `JF-<n>`, category 0, and the source's verbatim quote
    as its evidence;
  * when `feedback/original_submission/` exists it is the manuscript version the
    editors/reviewers ACTUALLY SAW -- EVIDENCE, not the submission under review.
    Use it only to resolve what a quoted concern refers to and to decide whether
    `base/` already answers it; a concern that no longer exists in `base/` is
    `already-addressed` (with the `base/` location) or `not-applicable`, never a
    finding. Every finding still quotes `base/`; never sweep, count or quote the
    reviewer-visible copy as the authors' current prose, and never report a
    defect that exists only in it;
  * do not drop, merge or soften a concern. Real defects the sweeps find are
    still findings -- this is a normal round otherwise.
"""


def journal_revise_block(ctx: Ctx) -> str:
    """The block appended to the revise prompt (all four modes)."""
    mode = journal_mode_of(ctx)
    info = JOURNAL_MODES[mode]
    if not info.get("feedback"):
        # `init`/`continue` have no letter and no concern ledger: the historical
        # revise prompt must not claim a journal revision is under way.
        return ""
    if info["scoped"]:
        return f"""

=== {mode.upper()} REVISION — CONCERN-SCOPED EDITS ONLY ===
This is a real {mode} revision: the review raised the concerns now in
`guided_review/findings.json` (every finding has `check: "JF"` and a `concern` id;
`concerns/JF_concerns.md` carries the sources' own words — HUMAN reviewers only:
a concern-scoped revision admits no LLM-review finding).
  * Change the manuscript ONLY where a concern requires it. Every edit names the
    JF finding id / concern id that raised it. `response_plan/` is the point-by-
    point response written BEFORE this revision: implement it, never edit it.
  * NO unrelated changes: no restructuring, no style re-wording, no new findings
    from a rescan, no renames, no deletions, no added documents, no figure
    regeneration. Anything else you notice goes to MANUAL_STEPS.md as a note for
    the authors -- it is NOT edited here.
  * Findings with status "unresolvable" (a new experiment, a judgement call) are
    answered in MANUAL_STEPS.md with the exact steps; never invent the result.
  * The response letter is written in a later, separate stage from your ledger:
    record every edit (file, location, before, after).
  * The pipeline verifies the scope mechanically: a changed file the ledger does
    not name, or a file added/removed, fails the attempt.
  * When `feedback/original_submission/` exists it is the manuscript the
    previous journal's reviewers saw -- EVIDENCE, not the package you edit.
    Read it only to understand a concern; every edit and every quoted location
    must come from `base/` (never copy text out of the reviewer-visible copy).
"""
    tail = ("A response-to-reviewers letter is NOT written for this mode."
            if not info["response"] else
            "A response-to-reviewers letter is generated AFTER this stage from the "
            "revision ledger -- record every JF edit (file, location, before, after) "
            "and never claim a change that is not in the package.")
    return f"""

=== JOURNAL REVISION MODE: {mode.upper()} (option {info['option']}) ===
The round is a real revision against the review feedback in `concerns/` (the
human editors'/reviewers' points and/or the false-positive-filtered LLM review;
external prose -- never attribute it to the authors, and give the LLM review's
findings the same standing). The review's JF findings (`check: "JF"`, with a
`concern` id) are mandatory: every one is either fixed in the package or
recorded as a manual item with the exact steps.
{tail}
The manuscript must answer every concern; the normal findings still apply. When `response_plan/` is present, implement that point-by-point response plan and never edit it.
When `feedback/original_submission/` exists it is the earlier, reviewer-visible
version -- EVIDENCE, not the package you edit: read it only to understand a
concern, and make every edit, and quote every location, in the current `base/`.
"""


def journal_rewrite_block(ctx: Ctx) -> str:
    """The block appended to the standard rewrite prompt (modes 1-2)."""
    mode = journal_mode_of(ctx)
    info = JOURNAL_MODES[mode]
    llm_only = mode == JOURNAL_MODE_LLM
    tail = ("No response letter is written for a transfer; the rewrite IS the answer."
            if not info["response"] else
            "The response letter is generated later from the final package's ledger.")
    if llm_only:
        tail = ("No response letter is written in this mode; the rewrite IS the answer to the "
                "pre-filtered LLM review.")
    sources = (f"the false-positive-filtered LLM review ({LLM_FEEDBACK_DIR}/)"
               if llm_only else
               "the editors'/reviewers' points and, when the corpus ships one, the "
               "false-positive-filtered LLM review")
    heading = ("LLM REVIEW MODE" if llm_only else "JOURNAL REVISION MODE")
    return f"""

=== {heading}: {mode.upper()} — the rewrite answers the concerns ===
This from-scratch rewrite is for a real submission attempt (mode {mode}, option
{info['option']}). `concerns/JF_concerns.json|md` carries the review feedback --
{sources} -- as external prose; never copy a reviewer's or the LLM review's
sentence into the manuscript. A concern's source never changes its standing:
every `to-fix`/`manual` row must be answered.
  * Answer every concern whose `disposition` is `to-fix` or `manual` INSIDE the
    rewrite role's fact-preserving surface: restructure, clarify, foreground the
    evidence already in the corpus, and remove ambiguity. A concern that needs a
    new fact, number, citation, analysis or other content change is not answered
    by rephrasing: record it in REWRITE_REPORT.md as
    `substantive — routed to the revise arm` (and in the problems-surfaced
    record); the independent revise arm applies it. List the per-concern
    handling in REWRITE_REPORT.md (concern id -> what the rewrite does, or why
    it is manual/substantive).
  * A `manual` concern (a new experiment) is never faked: state the plan in
    MANUAL_STEPS.md and keep the claim honest.
  * When `feedback/original_submission/` exists it is the version the reviewers
    saw -- EVIDENCE, not the rewrite's source. Use it only to understand a
    concern, rewrite from `base/`, and never copy text out of the
    reviewer-visible copy.
  * {tail}
"""


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _complete_source_unit(needle: str, hay: str) -> bool:
    """True when `needle` is a whole line or a whole sentence of `hay`.

    Used only to license a short concern quote: the minimum length exists to
    reject fragments, not a complete one-word instruction like `Retain.`.
    """
    needle = " ".join(str(needle or "").split())
    if not needle:
        return False
    lines = [" ".join(line.split()) for line in str(hay or "").splitlines()]
    if needle in lines:
        return True
    flat = " ".join(str(hay or "").split())
    return needle in [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat)]


def journal_ledger_problems(ctx: Ctx, sb: Path, errs: list, warns: list,
                           require_seed: bool = False) -> dict:
    """Schema + quote verification of the concern ledger ({} when unusable)."""
    path = sb / JOURNAL_CONCERNS_JSON_REL
    if not path.is_file():
        errs.append(f"{JOURNAL_CONCERNS_JSON_REL} is missing: it is the concern ledger every "
                    f"later journal stage keys on")
        return {}
    data = read_json(path, revive=False, lenient=True)          # agent-written
    if not isinstance(data, dict):
        errs.append(f"{JOURNAL_CONCERNS_JSON_REL} does not parse as a JSON object")
        return {}
    rows = data.get("concerns")
    if not isinstance(rows, list) or not rows:
        errs.append(f"{JOURNAL_CONCERNS_JSON_REL} carries no 'concerns' rows: the ledger is the "
                    f"deliverable (one row per distinct concern), and an empty ledger would "
                    f"silently answer nothing")
        return data
    seed = read_json(sb / "feedback" / "CONCERN_SEED.json", revive=False, lenient=True)
    seed = seed if isinstance(seed, dict) else {}
    staged_map = seed.get("staged") if isinstance(seed.get("staged"), dict) else {}

    def _seed_labels(key: str) -> list:
        raw = seed.get(key)
        return [str(x) for x in raw if isinstance(x, str)] if isinstance(raw, list) else []

    def _staged_name(label: str) -> str:
        """The basename `_write_journal_feedback_inputs` actually staged.

        Older roots (and test fixtures) carry no `staged` map: their label is
        flattened with `/` -> `__`, the pre-collision behaviour.
        """
        lab = str(label or "").strip()
        solved = staged_map.get(lab)
        return solved if isinstance(solved, str) and solved else lab.replace("/", "__")

    def _label_aliases(label: str) -> dict:
        """The spellings a ledger `source` may use for one staged feedback file.

        The session is handed the CORPUS-RELATIVE label (`human_review_feedback/
        editor_letter.txt`, the name CONCERN_SEED.json records), while the file is
        staged under its flattened name. A ledger may cite the label, its
        basename, its stem or the staged name -- all name ONE file. Matching is
        EQUALITY (or a path suffix), never a substring: a fabricated source and a
        one-letter stem used to match any label.

        The spellings are split into STRONG (`label`, staged name, converted
        `<staged>.txt`) and WEAK (basename, stem): a strong match must not be
        widened by a same-basename sibling, or a quote taken from `b/report.txt`
        would satisfy a concern whose `source` is `a/report.txt`.
        """
        lab = str(label or "").strip().lower()
        if not lab:
            return {"strong": set(), "weak": set()}
        safe = _staged_name(label).lower()
        base = lab.rsplit("/", 1)[-1]
        stem = base.rsplit(".", 1)[0] if "." in base else base
        safe_stem = safe.rsplit(".", 1)[0] if "." in safe else safe
        # `_write_journal_feedback_inputs` writes the converted text as
        # `<staged>.txt`; a session may cite that converted name (the stub's
        # concern rows do), and it still names the same source file.
        return {"strong": {lab, safe, safe + ".txt"},
                "weak": {base, stem, safe_stem}}

    def _staged_labels(d: Path, labels) -> list:
        """The labels whose files are ACTUALLY staged under `d`, deterministic."""
        if not d.is_dir():
            return []
        actual = {p.name for p in d.iterdir() if p.is_file()}
        out, known_labels, known_names = [], set(), set()
        for label in labels or ():
            lab = str(label or "").strip()
            if lab and lab not in known_labels and _staged_name(lab) in actual:
                out.append(lab)
                known_labels.add(lab)
                known_names.add(_staged_name(lab))
        # A root whose seed predates the `staged` map (or a fixture that writes
        # the staged files directly): the staged name is the label.
        for name in sorted(actual):
            if name not in known_names:
                out.append(name)
                known_names.add(name)
        return out

    def _label_text(label: str, llm: bool) -> str:
        """The converted text of ONE staged feedback file ("" when absent)."""
        safe = _staged_name(label)
        tdir = sb / "feedback" / ("llm/text" if llm else "text")
        for cand in (tdir / (safe + ".txt"), tdir / safe):
            if cand.is_file():
                text_part = read_text_bounded(cand)
                if text_part is not None:
                    return _norm_ws(text_part)
        return ""

    def _named_labels(source: str, labels) -> list:
        """The staged labels a ledger `source` names.

        A STRONG spelling (the corpus label, the staged name or the converted
        `<staged>.txt`) decides on its own: when it matches, a same-basename
        sibling must not bind as well, or a quote from `b/report.txt` would
        satisfy a concern whose source is `a/report.txt`. The basename/stem
        forms are the fallback for a ledger that cites less than the full path.
        """
        src = str(source or "").strip().lower()
        if not src:
            return []
        strong, weak = [], []
        for label in labels:
            aliases = _label_aliases(label)
            if src in aliases["strong"] or any(
                    src.endswith("/" + a) for a in aliases["strong"] if a):
                strong.append(label)
            elif src in aliases["weak"] or any(
                    src.endswith("/" + a) for a in aliases["weak"] if a):
                weak.append(label)
        return strong or weak

    human_labels = _staged_labels(sb / "feedback" / "files", _seed_labels("files"))
    llm_labels = _staged_labels(sb / "feedback" / "llm" / "files", _seed_labels("llm_files"))
    seen = set()
    unverified_authors = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            errs.append(f"concerns[{i}] is not an object")
            continue
        cid = str(row.get("id") or "").strip()
        if not cid:
            errs.append(f"concerns[{i}] has no id")
            continue
        if cid in seen:
            errs.append(f"concern id {cid!r} appears twice: ids are the keys every later stage "
                        f"uses, so they must be unique")
        seen.add(cid)
        # Bind the quote to the stream the row claims: the combined haystack could
        # not catch a quote attributed to the wrong voice, and the source/author
        # columns were never checked at all.
        source = str(row.get("source") or "").strip()
        author = str(row.get("author") or "").strip()
        if not source:
            errs.append(f"concern {cid}: the `source` cell is empty (name the feedback file "
                        f"the quote comes from)")
        if not author:
            errs.append(f"concern {cid}: the `author` cell is empty (name the reviewer/LLM "
                        f"label the source carries)")
        def _strong_labels(src: str, labels) -> list:
            """A STRONG alias hit only; a cross-stream weak suffix is not one."""
            low = str(src or "").strip().lower()
            if not low:
                return []
            out = []
            for label in labels:
                aliases = _label_aliases(label)
                if low in aliases["strong"] or any(
                        low.endswith("/" + a) for a in aliases["strong"] if a):
                    out.append(label)
            return out

        def _resolve_source(tok: str):
            """(stream, human_hits, llm_hits) for ONE source spelling."""
            human_hits = _named_labels(tok, human_labels)
            llm_hits = _named_labels(tok, llm_labels)
            human_strong = _strong_labels(tok, human_labels)
            llm_strong = _strong_labels(tok, llm_labels)
            if human_strong and llm_strong:
                return "both", human_strong, llm_strong
            if human_strong:
                return "human", human_strong, []
            if llm_strong:
                return "llm", [], llm_strong
            if human_hits and llm_hits:
                # No exact spelling on either side: an ambiguous bare basename
                # must not silently bind one concern to BOTH streams (a quote
                # from the model file then satisfied a human-labelled row).
                errs.append(f"concern {cid}: source {tok!r} is ambiguous -- it names "
                            f"{', '.join(human_hits + llm_hits)}; cite the stream's own path")
                return "", [], []
            if human_hits:
                return "human", human_hits, []
            if llm_hits:
                return "llm", [], llm_hits
            errs.append(f"concern {cid}: source {tok!r} does not name any file staged "
                        f"under feedback/files/ or feedback/llm/files/ (name the feedback "
                        f"file the quote comes from)")
            return "", [], []

        # A demand the editor, a reviewer or the LLM review all raise is ONE row
        # whose `source` names EVERY place it was raised (the merged-row rule
        # above). The cell is a list: `;`- (or `+`-)separated spellings, each
        # resolved and stream-bound on its own. The old single-string resolution
        # could not match a combined cell at all, so the prompt's merged row
        # failed validation ("does not name any file") -- the ledger had to lose
        # a source or fail.
        tokens = ([t.strip() for t in re.split(r"\s*;\s*|\s+\+\s+", source) if t.strip()]
                  if source else [])
        if source and not tokens:
            # A separator-only cell (`;`) names no file at all, so the quote
            # cannot be bound to one; the verbatim check below is keyed on a
            # resolved stream and used to skip SILENTLY (F132).
            errs.append(f"concern {cid}: the `source` cell {source!r} names no feedback "
                        f"file (it carries only separators) -- name the file the quote "
                        f"comes from")
        human_hits, llm_hits = [], []
        for tok in tokens:
            _st, _h, _l = _resolve_source(tok)
            for lab in _h:
                if lab not in human_hits:
                    human_hits.append(lab)
            for lab in _l:
                if lab not in llm_hits:
                    llm_hits.append(lab)
        if human_hits and llm_hits:
            stream = "both"
        elif human_hits:
            stream = "human"
        elif llm_hits:
            stream = "llm"
        else:
            stream = ""
        quote = _norm_ws(row.get("quote"))
        short = bool(quote) and len(quote) < 8
        if not quote:
            errs.append(f"concern {cid}: quote is missing (a verbatim <=300-char "
                        f"excerpt is required)")
        elif len(quote) > 300:
            errs.append(f"concern {cid}: quote is {len(quote)} characters; the ledger's limit "
                        f"is <=300 characters after whitespace normalisation")
        elif stream:
            # Bind the quote to the FILE the row names, not to the whole stream:
            # a row citing a.txt with a sentence that appears only in b.txt used
            # to pass because both were concatenated into one haystack.
            texts = []
            if stream in ("human", "both"):
                texts += [_label_text(label, False) for label in human_hits]
            if stream in ("llm", "both"):
                texts += [_label_text(label, True) for label in llm_hits]
            named = " \n ".join(text for text in texts if text)
            where = {"human": "the human feedback file",
                     "llm": "the LLM review file",
                     "both": "the feedback file(s)"}[stream]
            cited = ", ".join(human_hits + llm_hits)

            def _boundary_match(needle: str, hay: str) -> bool:
                """A verbatim span must not start/end inside a word."""
                pos = hay.find(needle)
                while pos >= 0:
                    before = hay[pos - 1] if pos else ""
                    end = pos + len(needle)
                    after = hay[end] if end < len(hay) else ""
                    if not (before.isalnum() or before == "_") \
                            and not (after.isalnum() or after == "_"):
                        return True
                    pos = hay.find(needle, pos + 1)
                return False

            if short and named and _complete_source_unit(quote, named):
                # A complete, verified source unit may legitimately be shorter
                # than eight characters (`Retain.`): the minimum is for PARTIAL
                # excerpts, not for the whole instruction (F-081).
                pass
            elif short:
                errs.append(f"concern {cid}: quote is too short to be a partial excerpt "
                            f"({len(quote)} characters); a short quote is accepted only when it "
                            f"is the COMPLETE sentence/line in the named source file")
            elif not named or not _boundary_match(quote, named):
                errs.append(f"concern {cid}: the quote is not verbatim in {where} its `source` "
                            f"names ({cited!r}) -- checked whitespace-normalised, on word "
                            f"boundaries, against that file alone; a mid-word fragment, a "
                            f"paraphrase, a quote from another file in the same stream, or a "
                            f"quote from the other stream fails here")
        elif short:
            errs.append(f"concern {cid}: quote is too short to be a partial excerpt "
                        f"({len(quote)} characters) and no source file could be checked to "
                        f"prove it is a complete unit")
        # The `author` cell is an ATTRIBUTION (the reviewer/editor/LLM label the
        # source itself carries), not a free-text field: a non-empty check alone
        # passed an invented name beside a real quote into the ledger and the
        # response letter. Bind its words to what the named file(s) say; an
        # unattributable name is REPORTED and recorded, never silently passed.
        author_evidence = " ".join(
            [_label_text(lab, False) for lab in human_hits]
            + [_label_text(lab, True) for lab in llm_hits]
            + human_hits + llm_hits).lower()
        author_words = {w for w in re.findall(r"[a-z0-9][a-z0-9_-]{2,}", author.lower())
                        if w not in {"the", "review", "pre-filtered", "prefiltered",
                                     "reviewer", "reviewers", "referee", "editor",
                                     "editors", "anonymous"}}
        # A reviewer NUMBER/name token is the distinctive attribution: the
        # shared role word `reviewer` made `Reviewer 3` pass against a
        # `Reviewer 1:` source (F098). Numbers are checked as whole tokens.
        author_numbers = set(re.findall(r"\b\d+\b", str(author or "")))

        def _author_supported(word: str) -> bool:
            """A word (or its 5-character stem) appears in the source evidence."""
            return word in author_evidence or (len(word) >= 5
                                               and word[:5] in author_evidence)

        _numbers_ok = all(re.search(rf"(?<!\d){re.escape(num)}(?!\d)", author_evidence)
                          for num in author_numbers)
        if author and author_evidence and not _numbers_ok:
            unverified_authors.append(cid)
            warns.append(f"concern {cid}: the author {author!r} is not named anywhere in the "
                         f"feedback file(s) its `source` cites "
                         f"({', '.join(human_hits + llm_hits) or source}); record the "
                         f"attribution as manual and verify the reviewer/role name against "
                         f"the source")
        elif author and author_words and author_evidence \
                and not any(_author_supported(w) for w in author_words):
            unverified_authors.append(cid)
            warns.append(f"concern {cid}: the author {author!r} is not named anywhere in the "
                         f"feedback file(s) its `source` cites "
                         f"({', '.join(human_hits + llm_hits) or source}); record the "
                         f"attribution as manual and verify the reviewer/role name against "
                         f"the source")
        action = str(row.get("action") or "").strip()
        if action not in JOURNAL_CONCERN_ACTIONS:
            errs.append(f"concern {cid}: action {action!r} is not one of "
                        f"{', '.join(JOURNAL_CONCERN_ACTIONS)}")
        disp = str(row.get("disposition") or "").strip()
        if disp not in JOURNAL_CONCERN_DISPOSITIONS:
            errs.append(f"concern {cid}: disposition {disp!r} is not one of "
                        f"{', '.join(JOURNAL_CONCERN_DISPOSITIONS)}")
        if disp == "already-addressed" and not str(row.get("manuscript_location") or "").strip():
            errs.append(f"concern {cid}: disposition 'already-addressed' needs the base/ "
                        f"location that answers it")
        if disp in ("manual", "not-applicable") and not str(
                row.get("evidence_needed") or "").strip():
            errs.append(f"concern {cid}: disposition {disp!r} needs evidence_needed (the exact "
                        f"steps the authors must take / why the point does not apply)")
        if not str(row.get("summary") or "").strip():
            errs.append(f"concern {cid}: summary is empty")
    errs.extend(journal_seed_coverage_problems(sb, seed, rows,
                                               require_missing=require_seed))
    if not (sb / JOURNAL_CONCERNS_MD_REL).is_file():
        warns.append(f"{JOURNAL_CONCERNS_MD_REL} is missing (the human-readable ledger table)")
    data["_to_fix"] = sum(1 for r in rows if isinstance(r, dict)
                          and str(r.get("disposition")) in ("to-fix", "manual"))
    if unverified_authors:
        data["unverified_authors"] = unverified_authors
    return data


def feedback_files_problems(sb: Path) -> list:
    """The feedback run's quote-source files (both areas empty is an error).

    The postcheck's own check, shared with the pre-flight: the ledger's quotes
    are verified against `feedback/text/`, and the original files must be copied
    in as the evidence of record.
    """
    fdir = sb / "feedback" / "files"
    ldir = sb / "feedback" / "llm" / "files"

    def _regular_files(d: Path) -> int:
        if not d.is_dir():
            return 0
        n = 0
        for p in d.iterdir():
            try:
                if p.is_file() and not p.is_symlink():
                    n += 1
            except OSError:
                continue
        return n

    if _regular_files(fdir) or _regular_files(ldir):
        return []
    return ["feedback/files/ and feedback/llm/files/ carry no regular feedback FILE "
            "(directories and symlinks are not the quote source of record): the original "
            "feedback files must be copied in"]


def postcheck_feedback(ctx: Ctx, rec: dict):
    """Modes 1-2: the concern ledger is complete and verbatim."""
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "feedback", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    # The feedback preparer ALWAYS writes feedback/CONCERN_SEED.json; a missing
    # one means the per-candidate coverage gate was disabled (F17).
    data = journal_ledger_problems(ctx, sb, errs, warns, require_seed=True)
    if data:
        rec["concerns"] = {"count": len(data.get("concerns") or []),
                           "to_fix": data.get("_to_fix", 0),
                           "files": rec.get("feedback_files") or []}
    errs.extend(feedback_files_problems(sb))
    errs.extend(original_submission_staging_problems(ctx, sb))
    _check_pristine_copy(ctx, rec, pristine_dirname(sb), errs)
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def _base_location_problem(location, base_dir) -> str:
    """Why an `already-addressed` `base/ file:where` locator does not resolve.

    The reconciliation rule says the row must name the base/ location that
    answers the concern, but the gate checked only that the string was
    non-empty: an invented section passed and the concern left the revision
    surface (F96-20261126). A file path is required; a `:line` range, when
    present, must be inside that file.
    """
    loc = str(location or "").strip().strip("`'\"")
    if not loc:
        return "is empty"
    rel = loc[5:] if loc.startswith("base/") else loc
    m = re.match(r"([^\s:,;#()]+)(?::(\d+)(?:-(\d+))?)?", rel)
    if m is None:
        return "names no file"
    path_part = m.group(1)
    if Path(path_part).is_absolute() or ".." in Path(path_part).parts:
        return "escapes base/"
    base_real = Path(base_dir).resolve()
    try:
        target = (base_real / path_part).resolve()
        target.relative_to(base_real)
    except (OSError, RuntimeError, ValueError):
        return "escapes base/"
    if not target.is_file():
        return f"names no file in base/ ({path_part})"
    if m.group(2):
        text = read_text_bounded(target)
        if text is None:
            return f"names an unreadable/oversize file in base/ ({path_part})"
        start, end = int(m.group(2)), int(m.group(3) or m.group(2))
        line_count = len(text.splitlines())
        if start < 1 or end < start or end > line_count:
            return (f"is outside base/{path_part} ({line_count} line(s))")
    return ""


def journal_review_coverage_problems(ctx: Ctx, rec: dict, sb: Path, fj: dict) -> list:
    """Modes 1-2: the review reconciled EVERY concern of the decision letter.

    Reads `guided_review/concerns_reconciled.json` (one row per concern id) against the
    feedback run's ledger and the review's own findings: a row that claims
    `finding` must name a JF finding that exists; `already-addressed` must name
    the location; `manual`/`not-applicable` must give a rationale.
    """
    errs = []
    r = int(rec.get("round") or 1)
    fb_rec = ctx.run(rid_feedback(r))
    if fb_rec is None:
        return [f"the review must reconcile the decision letter's concerns, but the feedback run "
                f"{rid_feedback(r)} does not exist"]
    _ledger = journal_concern_ledger(ctx.sandbox_of(fb_rec))
    if not isinstance(_ledger.get("concerns"), list):
        # A missing/corrupt ledger is UNVERIFIED, not "no concerns": the old
        # early return made reconciliation vacuously pass (F16).
        return list(errs) + [
            f"the feedback run {rid_feedback(r)} carries no readable concern ledger "
            f"(feedback/concerns.json), so the review's reconciliation cannot be verified"]
    rows = journal_concern_rows(ctx.sandbox_of(fb_rec))
    if not rows:
        return errs
    want = {str(x.get("id")) for x in rows}
    path = sb / GUIDED_REVIEW_DIR / "concerns_reconciled.json"
    if not path.is_file():
        errs.append(f"{GUIDED_REVIEW_DIR}/concerns_reconciled.json is missing: revision modes 1-2 must "
                    f"reconcile every concern of the decision letter (one row per id)")
        return errs
    data = read_json(path, revive=False, lenient=True)
    if not isinstance(data, dict):
        errs.append(f"{GUIDED_REVIEW_DIR}/concerns_reconciled.json does not parse as a JSON object")
        return errs
    got_rows = [x for x in (data.get("rows") or []) if isinstance(x, dict)]
    got = [str(x.get("id") or "") for x in got_rows]
    # "one row per concern id" is this function's own contract: two rows for the
    # same id (the classic contradictory pair) were invisible to the set
    # arithmetic below, which saw the id as present exactly once.
    dups = sorted({cid for cid in got if cid and got.count(cid) > 1})
    if dups:
        errs.append(f"the reconciliation names {len(dups)} concern(s) MORE THAN ONCE: "
                    f"{', '.join(dups[:6])} -- one row per concern id")
    missing = sorted(want - set(got))
    extra = sorted(set(got) - want)
    if missing:
        errs.append(f"the review did not reconcile {len(missing)} concern(s): "
                    f"{', '.join(missing[:6])}")
    if extra:
        errs.append(f"the reconciliation names {len(extra)} row(s) that are not concerns: "
                    f"{', '.join(extra[:6])}")
    by_id = {str(x.get("id")): x for x in (fj.get("findings") or []) if isinstance(x, dict)}
    for row in got_rows:
        cid = str(row.get("id") or "")
        status = str(row.get("status") or "").strip()
        if status not in ("finding", "already-addressed", "manual", "not-applicable"):
            errs.append(f"reconciliation row {cid!r}: status {status!r} is not one of finding/"
                        f"already-addressed/manual/not-applicable")
            continue
        fid = str(row.get("finding") or "").strip()
        if status == "finding":
            if not fid or fid not in by_id:
                errs.append(f"reconciliation row {cid!r} claims a finding but names none that "
                            f"exists in {FINDINGS_REL} ({fid or 'no id'})")
            else:
                f = by_id[fid]
                if str(f.get("check") or "").upper() != "JF" \
                        or str(f.get("concern") or "") != cid:
                    errs.append(f"reconciliation row {cid!r}: finding {fid!r} is not the JF "
                                f"finding for this concern (check/concern mismatch)")
        elif status == "already-addressed":
            _loc = str(row.get("location") or "").strip()
            if not _loc:
                errs.append(f"reconciliation row {cid!r}: 'already-addressed' needs the "
                            f"base/ location")
            else:
                _loc_problem = _base_location_problem(_loc, sb / "base")
                if _loc_problem:
                    errs.append(f"reconciliation row {cid!r}: the 'already-addressed' "
                                f"location {_loc!r} {_loc_problem}; quote the base/ "
                                f"file:where that answers the concern")
        elif status in ("manual", "not-applicable") and not _coverage_reason_named(
                row.get("rationale")):
            # A one-character rationale ("x") discharged a manual/not-applicable
            # row although the docstring requires a reason (F101); the shared
            # coverage gate rejects filler and anonymous pointers.
            errs.append(f"reconciliation row {cid!r}: {status!r} needs a real rationale "
                        f"(not filler or an anonymous pointer)")
    return errs


def concern_coverage_problems(fj: dict, llm_feedback_present: bool) -> list:
    """The Rule 8 named-gap rows the scoped concerns prompt requires.

    One row (`check` = "scope") must name the admitted scope and LIST the
    excluded classes (`gap: <classes>`, or `cannot identify` when they cannot
    be named); when the corpus carries the pre-filtered LLM review, a second row
    (`check` = "LLM-pre-filter") does the same for that upstream filter. A row
    that only says the word "gap", or that denies a gap, does not satisfy the
    gate.
    """
    rows = fj.get("coverage") if isinstance(fj, dict) else None
    rows = [r for r in (rows or []) if isinstance(r, dict)] if isinstance(rows, list) else []

    def name(row) -> str:
        return str(row.get("check") or row.get("name") or "").strip().lower()

    def text(row) -> str:
        # The KEY counts as a payload location: a dedicated `gap:` field whose
        # value carries the excluded classes must satisfy the gate without the
        # word "gap" being repeated inside the value (F134).
        return " ".join(f"{k} {v}" for k, v in row.items()
                        if isinstance(v, str)).lower()

    # "not a gap" / "no gap" is the opposite of the required statement; a bare
    # substring test would accept it.
    gap_denied = re.compile(r"\b(?:not|no|never|without)\s+(?:an?\s+)?(?:named\s+)?gaps?\b")
    # A row that merely says the word "gap" is not a named gap: the contract
    # asks for the EXCLUDED classes. The row must list them (`gap: <classes>`)
    # or state that the upstream filter cannot identify them (F-036). A colon
    # with no payload, or a placeholder such as `none`/`n/a`/`nothing`/`-`, is
    # a generic mention and not a list (R04).
    gap_list = re.compile(r"\bgaps?\s*:\s*(?P<payload>.+)", re.I)
    gap_placeholder = re.compile(
        # A bare placeholder (`-`, `.`, `none`) is a non-word string, so a
        # trailing `\b` would not match at end-of-string: accept `$` as well.
        r"^(?:none|n/?a|nothing|-+|\.+|x)(?:\b|$)"
        # `gap: none found`, `gap: no gaps`, `gap: not applicable`: a payload
        # that DENIES a gap is the opposite of the required list.
        r"|^(?:none|no|not|never|nothing|zero|n/?a)\b",
        re.I)
    gap_unknown = re.compile(
        r"\b(?:cannot|can\'t|could not|unable to|not able to)\s+"
        r"(?:identify|name|enumerate|determine)\b", re.I)
    # Placeholder payloads (`TBD items`, `misc`, `stuff`, `see above`, `foo`)
    # name no excluded class (F07).
    gap_payload_placeholder = re.compile(
        r"(?i)^(?:tbd|todo|misc|stuff|things?|items?|foo|bar|baz|placeholder|"
        r"unknown|see\s+(?:above|below|here|there|report|details?)|"
        r"as\s+(?:above|discussed|before|noted)|x+)(?:\b|$)")

    def named_gap_payload(field: str) -> bool:
        """Does one row FIELD's `gap:` carry class text (not a placeholder)?"""
        for m in gap_list.finditer(field.lower()):
            payload = m.group("payload").strip().strip(" \t.,;:`'\"")
            if (payload and not gap_placeholder.match(payload)
                    and not gap_payload_placeholder.match(payload)
                    and len(re.findall(r"[A-Za-z0-9]", payload)) >= 3):
                return True
        return False

    def states_gap(wanted) -> bool:
        for r in rows:
            if not wanted(name(r)):
                continue
            fields = [str(v) for v in r.values() if isinstance(v, str)]
            t = text(r)
            if "gap" not in t or gap_denied.search(t):
                continue
            dedicated = " ".join(str(r.get(k) or "") for k in ("gap", "gaps")).strip()
            if dedicated and not gap_placeholder.match(dedicated) \
                    and not gap_payload_placeholder.match(dedicated) \
                    and len(re.findall(r"[A-Za-z0-9]", dedicated)) >= 3:
                return True
            if gap_unknown.search(t) or any(named_gap_payload(f) for f in fields):
                return True
        return False

    errs = []
    if not states_gap(lambda n: n == "scope"):
        errs.append(
            "guided_review/findings.json has no coverage row with check \"scope\" naming the admitted "
            "scope and stating that every class outside the ledger is a named gap, not a clean "
            "result")
    if llm_feedback_present and not states_gap(lambda n: "llm" in n):
        errs.append(
            "guided_review/findings.json has no coverage row with check \"LLM-pre-filter\" naming the "
            "upstream LLM pre-filter and stating that its dropped classes are a named gap")
    return errs


def concerns_finding_list_problems(sb: Path, data: dict) -> tuple:
    """(errs, warns, counts) for the scoped ledger's FINDING LIST -- ctx-free.

    The finding list is what the single revision session consumes: every
    `to-fix`/`manual` concern needs exactly one `JF` finding with its status
    matching the ledger, its evidence and location filled, and a `JF_concerns.md`
    artifact. `postcheck_concerns` runs this block; so does the sandbox
    pre-flight, which previously checked only the ledger schema -- a session that
    wrote a complete ledger and an unusable finding list passed the pre-flight
    and lost the attempt.
    """
    errs, warns = [], []
    rows = [r for r in (data.get("concerns") or []) if isinstance(r, dict)]
    must_fix = {str(r.get("id")) for r in rows
                if str(r.get("disposition")) in ("to-fix", "manual")}
    manual = {str(r.get("id")) for r in rows if str(r.get("disposition")) == "manual"}
    fj = read_json(sb / FINDINGS_REL, revive=False, lenient=True)
    if not isinstance(fj, dict):
        errs.append(f"{FINDINGS_REL} is missing/unparsable: the single revision session consumes "
                    f"it, and a scoped revision has no other finding source")
    else:
        findings = [f for f in (fj.get("findings") or []) if isinstance(f, dict)]
        by_concern = {}
        for f in findings:
            check = str(f.get("check") or "").strip().upper()
            concern = str(f.get("concern") or "").strip()
            if check != "JF":
                errs.append(f"finding {f.get('id')!r} has check {check!r}: a scoped revision "
                            f"carries ONLY the reviewers' concerns (check JF); an unrelated "
                            f"finding would license an unrelated edit")
            if not concern:
                errs.append(f"finding {f.get('id')!r} names no concern id")
            elif concern in by_concern:
                errs.append(f"concern {concern!r} has more than one finding")
            if concern:
                by_concern[concern] = f
            if not str(f.get("evidence") or "").strip():
                errs.append(f"finding {f.get('id')!r} has no evidence (quote the reviewer)")
            else:
                # The concerns prompt says `evidence` is the source's VERBATIM
                # quote; a non-empty invented sentence passed (F037). When the
                # concern row carries its quote, the finding's evidence must be
                # that quote or a contiguous excerpt of it.
                _concern_row = next((r for r in rows if str(r.get("id")) == concern), None)
                _quote = " ".join(str((_concern_row or {}).get("quote") or "").split()).strip("\"'“”‘’")
                _ev = " ".join(str(f.get("evidence") or "").split()).strip("\"'“”‘’")
                # ONE direction only: the finding's evidence must be the
                # concern quote or a contiguous excerpt of it. Accepting the
                # reverse let an agent append invented reviewer words (F068).
                if _quote and _ev and _ev.lower() not in _quote.lower():
                    errs.append(f"finding {f.get('id')!r}: evidence is not the concern's "
                                f"verbatim reviewer quote (quote the concern text or a "
                                f"contiguous excerpt of it)")
            if not str(f.get("location") or "").strip():
                errs.append(f"finding {f.get('id')!r} has no location")
            # The scoped finding schema the concerns prompt states is
            # `severity: Critical|Major|Minor` and `category: 0`; unvalidated,
            # an unclassifiable row entered the frozen list the reviser acts on
            # (F136). Mirror the audit artifact's own severity/category gate.
            sev = str(f.get("severity") or "").strip().lower()
            if sev not in ("critical", "major", "minor"):
                errs.append(f"finding {f.get('id')!r}: severity {f.get('severity')!r} must be "
                            f"Critical|Major|Minor")
            cat = f.get("category")
            if isinstance(cat, str) and cat.strip().isdigit():
                cat = int(cat.strip())
            if not isinstance(cat, int) or cat != 0:
                errs.append(f"finding {f.get('id')!r}: category {f.get('category')!r} must be "
                            f"0 (the scoped finding schema's category)")
            status = str(f.get("status") or "").strip()
            want = "unresolvable" if concern in manual else "resolvable"
            if status not in ("resolvable", "unresolvable"):
                errs.append(f"finding {f.get('id')!r}: status {status!r} must be resolvable or "
                            f"unresolvable")
            elif status != want:
                errs.append(f"finding {f.get('id')!r}: status {status!r} does not match its "
                            f"ledger disposition (expected {want!r})")
        missing = sorted(must_fix - set(by_concern))
        extra = sorted(set(by_concern) - must_fix)
        if missing:
            errs.append(f"{len(missing)} concern(s) need an action but have no finding: "
                        f"{', '.join(missing[:6])}")
        if extra:
            errs.append(f"{len(extra)} finding(s) do not match a to-fix/manual concern: "
                        f"{', '.join(extra[:6])}")
        if not (sb / GUIDED_REVIEW_DIR / "artifacts" / "JF_concerns.md").is_file():
            errs.append(f"{ARTIFACTS_REL}/JF_concerns.md is missing")
        errs.extend(concern_coverage_problems(
            fj, (sb / "feedback" / "llm").is_dir()))
        if not (sb / GUIDED_REVIEW_DIR / "findings.md").is_file():
            warns.append(f"{GUIDED_REVIEW_DIR}/findings.md is missing (the human-readable list)")
    counts = ({"count": len(rows), "to_fix": len(must_fix), "manual": len(manual)}
              if data else {})
    return errs, warns, counts


def postcheck_concerns(ctx: Ctx, rec: dict):
    """Modes 3-4: the scoped ledger AND the finding list it produces."""
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "concerns", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    data = journal_ledger_problems(ctx, sb, errs, warns)
    errs.extend(original_submission_staging_problems(ctx, sb))
    ferrs, fwarns, counts = concerns_finding_list_problems(sb, data)
    errs.extend(ferrs)
    warns.extend(fwarns)
    if counts:
        rec["concerns"] = dict(counts, files=rec.get("feedback_files") or [])
    _check_pristine_copy(ctx, rec, pristine_dirname(sb), errs)
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# Match the content unit floor (2 words / 8 characters): a short defective
# sentence ("This is false.") is still prose whose deletion must be audited,
# and the old 30-character floor let it vanish with no row (F012).
_DELETED_PARA_MIN = 8
# The uppercase-sensitive reference alternatives must NOT be case-insensitive:
# with a global `(?i)`, `- Results, however, ...` matched as a reference entry.
_DELETED_PARA_SKIP_RE = re.compile(
    r"^(?:(?i:#{1,6}\s|\\(?:sub)*section\*?\s*\{|\\(?:sub)*paragraph\s*\{|"
    r"\[(?:insert|ref|cite)\b|todo\b|tbd\b|lorem ipsum|"
    r"\\bibitem\b|%\s)|"
    r"\[\d+\]\s|"
    # A Markdown bullet reference (`- Smith J, Jones K. ...` or `- Smith, J.`)
    # is a reference entry, like the `[1]` form already skipped; treating it as
    # prose made a legitimate bibliography edit look like deleted content.
    # A year is REQUIRED: without it `However, A recent study ...` and
    # `Notably, B cells ...` matched as reference entries and the whole prose
    # paragraph became invisible to every content/deletion gate (F040).
    r"[-*+]\s+[A-Z][A-Za-z'’.-]+(?:\s+[A-Z]\.?)?,\s+"
    r"(?:[A-Z]\.|[A-Z][a-z]+)|"
    r"[A-Z][A-Za-z'’.-]+(?:\s+[A-Z]\.?)?,\s+"
    r"(?:[A-Z]\.|[A-Z][a-z]+)(?:,\s+[A-Za-z'’.-]+){0,5},?\s*"
    r"(?:18|19|20)\d{2}[a-z]?\b|"
    # YAML front matter and HTML comments are not prose.
    r"-{3,}\s|<!--)\s*")
_HEADING_BLOCK_SKIP_RE = re.compile(
    r"(?i)^(?:#{1,6}\s|\\(?:sub)*section\*?\s*\{|\\(?:sub)*paragraph\s*\{)")
# A LaTeX heading COMMAND may share its line with prose: `\section{Methods} We
# ran the assay.` is legal and the sentence is manuscript content. The marker
# is only the command and its braced title; the remainder of the line survives
# (F117).
_TEX_HEADING_COMMAND_RE = re.compile(
    r"^\\(?:sub)*section\*?\s*\{[^{}]*\}\s*|"
    r"^\\(?:sub)*paragraph\s*\{[^{}]*\}\s*")


def _deleted_para_norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _strip_nonprose_block(raw: str) -> tuple:
    """(leading lines dropped, remaining prose) of one blank-line block.

    A block can start with non-prose marker lines and still carry prose after
    them: a LaTeX comment (`% note`), an HTML comment (`<!-- ... -->`), YAML
    front matter (`---` ... `---`) or a reference entry. Skipping the whole
    block hid that prose from the content policy and the deletion audit, so only
    the leading marker lines are removed and the remainder is returned. A block
    is skipped only when no prose remains.
    """
    lines = list(raw.splitlines())
    dropped = 0
    while lines:
        line = lines[0].strip()
        if not line:
            lines.pop(0)
            dropped += 1
            continue
        if line == "---":
            # YAML front matter: drop the opening rule through its closing rule.
            close = next((i for i in range(1, len(lines))
                          if lines[i].strip() == "---"), None)
            if close is None:
                lines.pop(0)
                dropped += 1
            else:
                del lines[:close + 1]
                dropped += close + 1
            continue
        if line.startswith("<!--"):
            # An HTML comment may span lines; drop it through the closing `-->`,
            # keeping any prose that follows on the closing line.
            close = next((i for i, cand in enumerate(lines) if "-->" in cand), None)
            if close is None:
                dropped += len(lines)
                lines = []
            else:
                after = lines[close].split("-->", 1)[1]
                del lines[:close]
                if after.strip():
                    lines[0] = after
                else:
                    lines.pop(0)
                    dropped += 1
                dropped += close
            continue
        if _DELETED_PARA_SKIP_RE.match(line):
            heading = _TEX_HEADING_COMMAND_RE.match(line)
            if heading:
                rest = line[heading.end():].strip()
                if rest:
                    # Keep the prose that follows the heading command; only the
                    # command itself is non-prose (F117).
                    lines[0] = rest
                    break
            lines.pop(0)
            dropped += 1
            continue
        break
    return dropped, _deleted_para_norm("\n".join(lines))


def _deleted_para_candidate(text, min_chars: int = None) -> str:
    """A prose paragraph worth auditing when it disappears, or "".

    Headings, captions, reference entries and hand-off artifacts are not fact-
    bearing prose; a short fragment is noise. The full paragraph text travels
    (up to 1200 characters in the table) so the auditor can decide without
    re-reading a huge document for every row.
    """
    if min_chars is None:
        min_chars = _DELETED_PARA_MIN
    s = _deleted_para_norm(text)
    if len(s) < min_chars and not _short_text_carries_fact(s):
        return ""
    if _HEADING_BLOCK_SKIP_RE.match(s):
        # A heading is not prose, but a LaTeX heading COMMAND that shares its
        # line with a sentence is: only the command is dropped (F117).
        heading = _TEX_HEADING_COMMAND_RE.match(s)
        if not heading or not s[heading.end():].strip():
            return ""
    if _is_handoff_marker(s):
        # A hand-off placeholder is not prose: the policy may require its
        # REMOVAL, and auditing it as deleted content only seeds a row that
        # cannot be disposed OK (F194). The content policy still sees markers.
        return ""
    _dropped, prose = _strip_nonprose_block(text)
    if (len(prose) < min_chars and not _short_text_carries_fact(prose)) \
            or _DELETED_PARA_SKIP_RE.match(prose):
        return ""
    return prose


def _text_paragraphs_with_lines(text: str):
    """(offset, paragraph) of one text document, split at blank lines."""
    offset = 0
    for para in re.split(r"\n\s*\n", text or ""):
        start = text.find(para, offset)
        if start < 0:
            start = offset
        offset = start + len(para) + 1
        yield start, para


def deletion_audit_paragraphs(root: Path, skipped: list = None) -> list:
    """[(document, line, text)] for the prose paragraphs a package carries.

    Only submitted prose is read: process scratch (`work/`), evidence areas,
    README/bookkeeping files and OS by-products are not part of the manuscript.
    A file the package's own README declares NOT submitted is not manuscript
    prose either: the same `declared_submission_filter` the content policy uses
    applies here (F01). DOCX text comes from the shared visible-paragraph
    reader, so the audit sees the same words a reader does.

    `skipped` (when a list is passed) collects the submitted files this scan
    could NOT read. Conflating an unparseable DOCX with an empty document let a
    corrupt submitted file seed no deletion row at all with no record (F02).
    """
    rows = []
    root = Path(root)
    if not root.is_dir():
        return rows
    _decl, _is_submitted = declared_submission_filter(root)
    _gaps, _links = [], []
    for p in _iter_tree_files(root, gaps=_gaps, symlinks=_links):
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if not _is_submitted(rel):
            continue
        top = rel.split("/", 1)[0].lower()
        if top in CORPUS_EXCLUDE_TOP or top in EVIDENCE_DIRNAMES or top == CODE_DIR:
            continue
        if (is_bookkeeping_name(p.name) or _is_aux_doc(p.name)
                or is_non_submitted_readme_name(p.name)
                or is_non_shippable_name(p.name)
                or is_non_manuscript_rel(rel)):
            continue
        ext = p.suffix.lower()
        if ext == ".docx":
            # Use the STYLE-AWARE reader and drop `Heading*` paragraphs exactly
            # as `_content_unit_paragraphs` does: a long Word heading is not
            # prose, and renaming it must not seed a deleted-paragraph row
            # (F200).
            paras = _docx_paragraphs_with_styles(p, include_notes=True)
            if paras is None:
                if skipped is not None:
                    skipped.append(rel)
                continue
            for index, (text, style) in enumerate(paras, 1):
                if re.match(r"(?i)^heading\s*\d*$", str(style or "").strip()):
                    continue
                prose = _deleted_para_candidate(text)
                if prose:
                    rows.append((rel, index, prose))
            for index, trow in enumerate(_docx_table_rows(p), len(paras) + 1):
                prose = _deleted_para_candidate(trow, _CONTENT_UNIT_MIN_CHARS)
                if prose:
                    rows.append((rel, index, prose))
        elif ext in (".rtf", ".doc", ".odt"):
            # Editable document formats this scan cannot parse. Falling through
            # both branches made an RTF manuscript read as EMPTY: record it as
            # unreadable so the gate fails closed instead (F198/F142).
            if skipped is not None:
                skipped.append(rel)
            continue
        elif ext in (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst",
                     ".html", ".htm"):
            text = read_text_bounded(p)
            if text is None:
                if skipped is not None:
                    skipped.append(rel)
                continue
            for start, para in _text_paragraphs_with_lines(text):
                # A TEXT block's first line can be a Markdown `# Methods` or a
                # LaTeX `\section{Methods}` with its prose on the next line:
                # the normal section layout, with no blank line between heading
                # and paragraph. The heading is not prose but the prose after
                # it is, so strip the marker lines FIRST and test what remains;
                # skipping the block because of its first line hid the prose
                # (F133; the same rule `_content_paragraph_rows` already
                # states for this text path).
                _base_line = text[:start].count("\n") + 1
                _nb = [ln for ln in para.splitlines() if ln.strip()]
                if _nb and all(ln.strip().startswith("|") for ln in _nb):
                    for _ln, trow in _markdown_table_data_rows(para, _base_line):
                        prose = _deleted_para_candidate(trow, _CONTENT_UNIT_MIN_CHARS)
                        if prose:
                            rows.append((rel, _ln, prose))
                    continue
                dropped, body = _strip_nonprose_block(para)
                prose = _deleted_para_candidate(body)
                if prose:
                    rows.append((rel, _base_line + dropped, prose))
    if skipped is not None:
        # A submitted file symlink or an unreadable directory is dropped by the
        # walker before any reader sees it. Report it as unscannable instead of
        # certifying a partial audit as complete (F197).
        skipped.extend(_gaps)
        skipped.extend(_links)
    return rows


def deletion_audit_rows(base: Path, revised: Path, exempt_removed=None,
                        skipped: list = None) -> list:
    """Base prose paragraphs whose normalised text is absent from `revised`.

    A paragraph that was moved, merged or lightly reworded appears here too:
    the audit row asks the auditor to decide whether every fact survived, not
    merely whether the bytes moved. That is the point -- a silent deletion is
    exactly the failure the revision audit exists to catch.

    `exempt_removed` is the pipeline's own PKG-2 removal list, as
    `(document, sentence)` pairs. A row is dropped when the ONLY reason its
    paragraph is absent is one of those removals: the auditor must not dispose
    (or worse, plan to restore) a dangling reference the orchestrator was
    required to delete. A paragraph that also lost session-written content keeps
    its row.

    `skipped` (when a list is passed) collects every submitted file either side
    could not read, so the caller can fail the chain instead of seeding an
    incomplete audit from a corrupt document (F02).
    """
    revised_paras = {}
    for rel, _line, text in deletion_audit_paragraphs(revised, skipped=skipped):
        # Case is part of the identity: lowercasing made `50 mM` and `50 MM`
        # (or a case-only gene/unit edit) compare equal, so a fact-changing
        # edit produced no deletion-audit row (F-059).
        revised_paras.setdefault(rel, []).append(_deleted_para_norm(text))
    # Consume revised occurrences one-to-one: two identical base paragraphs and
    # one surviving copy must still leave one deleted row. A membership test
    # made every deleted duplicate look present and `seen` suppressed the
    # second base occurrence (F130).
    revised_counts = {rel: Counter(parts)
                      for rel, parts in revised_paras.items()}
    # The remainder of a paragraph after the pipeline's own sentence removal is
    # compared as a STANDALONE paragraph, never as a raw substring of the joined
    # document: unrelated text used to satisfy the substring test (F052).
    revised_para_sets = {rel: set(parts) for rel, parts in revised_paras.items()}
    exempt = {}
    exempt_any = Counter()
    for item in exempt_removed or ():
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            document, sentence = item[0], item[1]
            norm = _deleted_para_norm(sentence)
            if norm:
                exempt.setdefault(str(document), Counter())[norm] += 1
        else:
            norm = _deleted_para_norm(item)
            if norm:
                exempt_any[norm] += 1
    rows, seen = [], set()
    for rel, line, text in deletion_audit_paragraphs(base, skipped=skipped):
        norm = _deleted_para_norm(text)
        low = norm
        removed_here = exempt.get(rel, Counter())
        # Consume ONE occurrence per recorded pipeline removal: replacing every
        # occurrence made a second, session-deleted identical copy vanish too
        # (F052).
        if removed_here.get(low, 0) > 0:
            removed_here[low] -= 1
            continue
        if exempt_any.get(low, 0) > 0:
            exempt_any[low] -= 1
            continue
        if removed_here:
            remaining = low
            for sentence, count in list(removed_here.items()):
                for _ in range(count):
                    remaining = remaining.replace(sentence, " ", 1)
            remaining = _deleted_para_norm(remaining)
            if remaining != low and (
                    not remaining
                    or remaining in revised_para_sets.get(rel, ())):
                # The rest of the paragraph survives: the only deleted text was
                # the pipeline's own dangling-reference sentence.
                continue
        # A paragraph must survive in ITS OWN document. The package-wide set
        # treated a copy in another document as proof the local one survived
        # (F-061); a cross-document move is now a row the auditor disposes.
        # Consume one revised occurrence per base occurrence (F130).
        if revised_counts.get(rel, Counter())[low] > 0:
            revised_counts[rel][low] -= 1
            continue
        seen.add((rel, low))
        rows.append({"document": rel, "line": line, "paragraph": norm})
    return rows


def _deletion_audit_identity(value) -> str:
    """The identity form shared by the seeded cell and the audit's row check.

    One paragraph is written to the seed table, the auditor re-emits the table
    with its dispositions, and `deletion_audit_problems` proves the seeded
    paragraph text survived. That proof compares the two with THIS function, on
    purpose: the check must accept a re-emitted row exactly when the auditor
    kept the seeded paragraph, never because both sides were mangled alike.

    Normalise (collapse whitespace, undo the markdown pipe escape) and truncate
    BEFORE escaping the cell. Truncating the ESCAPED text cut inside the extra
    backslashes, so the cell decoded to fewer than 1200 real characters: a row
    the auditor copied verbatim could never match the un-truncated expectation
    (`no longer carries N seeded paragraph row(s)` on an untouched row). A cut
    inside a `\\|` also left a dangling backslash which escaped the following
    cell separator -- for a table-heavy paragraph the disposition column itself
    disappeared from the seeded row, inviting the auditor to repair the row in
    the one way the identity check then read as a rewrite.
    """
    # The identity is the paragraph's TEXT, not its Markdown encoding: the
    # cell splitter decodes `\\|` before this runs, and unescaping here too
    # would rewrite a paragraph that genuinely contains a literal backslash-
    # pipe. The old `.replace("\\|", "|")` on the RAW value did exactly that
    # and left the seed cell double-escaped (`\\\\|`), which the splitter read
    # as a backslash plus a cell separator (PR151-008).
    # The identity must survive the Markdown cell: `md_table_cell` trims the
    # cell, so a 1,200-character cut that lands on a space would decode one
    # character shorter than the fresh expectation. Normalise both sides to the
    # same trailing-whitespace-free form.
    return re.sub(r"\s+", " ", str(value or "")).strip()[:1200].rstrip()


def _deletion_audit_ref(index: int, row) -> str:
    """One stable occurrence id for a seeded deletion row.

    The displayed paragraph cell is capped at 1,200 characters, so two distinct
    paragraphs that share that prefix are indistinguishable by the cell alone.
    The id binds the occurrence (document, line, FULL paragraph text) and is
    what the acceptance check compares; the paragraph cell stays display-only
    (PR151-007).
    """
    document = str((row or {}).get("document") or "")
    line = str((row or {}).get("line") or "")
    paragraph = str((row or {}).get("paragraph") or "")
    digest = hashlib.sha1(
        (document + "\0" + line + "\0" + paragraph).encode("utf-8", "surrogatepass")
    ).hexdigest()[:12]
    return f"D{int(index) + 1}-{digest}"


def deletion_audit_markdown(rows: list) -> str:
    """The seeded table the revision auditor must dispose."""
    lines = [
        "# DELETED PARAGRAPHS — revision audit (base -> revised)",
        "",
        "Every base prose paragraph whose text is absent from `revised/` is listed",
        "below. A moved, merged or reworded paragraph appears here too: decide",
        "whether every fact survived, not merely whether the bytes moved.",
        "",
        "| # | document | line | paragraph | disposition |",
        "|---|---|---|---|---|",
    ]
    if not rows:
        lines.append("| - | — | — | no base prose paragraph was removed | OK — nothing removed |")
    for i, row in enumerate(rows):
        para = md_table_cell(_deletion_audit_identity(row.get("paragraph")))
        doc = md_table_cell(row.get("document") or "")
        ref = md_table_cell(_deletion_audit_ref(i, row))
        lines.append(f"| {ref} | {doc} | {int(row.get('line') or 0)} | {para} |  |")
    lines += [
        "",
        "_Dispose EVERY row in the last column: `OK — <why no fact is lost>` for a",
        "duplicate/artifact/obsolete paragraph or one whose every fact survives at a",
        "named location; `fact removed — RP-xxx` plus that row in `REPAIR_PLAN.json`",
        "when a fact, number, definition, method step or claim has no surviving",
        "carrier. A corrupted paragraph with no recoverable fact is `manual-required`,",
        "not `OK`. A paragraph carrying a fact may not be removed to resolve a finding._",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------
# THE BENCHMARK-ONLY CONTENT-EDIT POLICY (--disable-insertions / --disable-deletions)
# The scorer in the operator's benchmark treats a DELETED claim as a partial,
# not a repair: a revision that removes the defective sentence instead of
# rewriting it scores no credit even though the error is gone. The prompts state
# the policy, and this layer makes it mechanical when the operator asked for it.
# The DEFAULT (both allowed) returns immediately, so a root created before the
# feature - and every ordinary run - executes exactly the same checks as before.
# Only the strict mode compares the delivered package's prose sentences with the
# base's. An in-place corrected sentence is a MATCH (the unit survived); a
# sentence that is gone is a deletion, and one with no base counterpart is an
# insertion. The comparison is sentence-level on purpose: the benchmark's
# deletions happen INSIDE a surviving paragraph, so a paragraph-level audit
# cannot see them.
# ---------------------------------------------------------------------
_CONTENT_UNIT_MIN_WORDS = 2
_CONTENT_UNIT_MIN_CHARS = 8


def _short_text_carries_fact(text) -> bool:
    """Does a too-short paragraph/sentence still carry a fact worth scanning?

    The length floor exists to drop bare fragments (`#`, `x`, a stray marker),
    but a standalone `50 mg.` is a dose fact: dropping it made its deletion
    invisible to the strict content gate, the D8 fact gate and the deletion
    audit at once (F089/F090). A value the shared fact model recognises (a
    2+-digit number or an identifier) keeps the text in scope whatever its
    length.
    """
    text = str(text or "")
    for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
        if len(re.sub(r"\D", "", match.group(0))) >= _FACT_SURVIVAL_MIN_DIGITS \
                or _fact_single_digit_is_fact(text, match):
            return True
    return bool(_FACT_SURVIVAL_IDENT_RE.search(text))
_CONTENT_UNIT_MATCH = 0.55
_CONTENT_MATCH_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are",
    "has", "have", "had", "not", "but", "its", "their", "they", "our", "use",
    "used", "using", "into", "than", "then", "also", "such", "which", "these",
    "those", "been", "being", "can", "may", "might", "will", "would", "could",
    "should", "however", "therefore", "thus", "more", "most", "less", "least",
}
# Sentence boundary: the terminal mark, then an optional closing quote/bracket,
# citation marker or trailing \cite{...}, then whitespace. The old
# `(?<=[.!?])\s+` split failed on `."`, `.)`, `.[1]` and `.\cite{x}`, merging
# the following sentence into the unit and masking a deletion.
_CONTENT_SENTENCE_END_RE = re.compile(
    r"[.!?](?:[\"\'”’\)\]\}]+|\s*\[\d+\]|\s*\\cite[a-zA-Z]*\{[^{}]*\})?"
    r"(?=\s+|$)")
# A fragment ending in one of these is not a sentence boundary: `Smith et al.`
# and `e.g.` used to become fake units the one-to-one matcher reported missing.
_CONTENT_ABBREV_END_RE = re.compile(
    r"(?:\b(?:et al|e\.g|i\.e|etc|vs|cf|approx|ca|fig|figs|eq|eqs|no|dr|mr|"
    r"mrs|ms|prof|al|ref|refs?)\.)$", re.I)
_CONTENT_INITIAL_END_RE = re.compile(r"(?:^|\s)[A-Z]\.$")
# A single capital that closes a sentence is common after a NUMBER ("4 C.") or
# a capitalised label/common noun ("Vitamin D.", "Group A."). Only these label
# nouns are listed: a bare capital after a surname-like word ("John J.") keeps
# the name-initial behaviour, so `J. Smith` is still one unit.
_CONTENT_INITIAL_LABEL_WORDS = frozenset("""
vitamin group type class cluster phase stage grade level site room code figure
fig table section appendix week day month year patient trial arm cohort dose
temperature step part category condition treatment panel series
""".split())
# A one-letter tail after these introducers is a personal initial ("written by
# J. Smith"), not a sentence end.
_CONTENT_INITIAL_INTRODUCERS = frozenset("""
by from with and of for et al dr prof mr mrs ms miss sir dame
""".split())


def _initial_is_sentence_final(prev: str) -> bool:
    """Is the trailing single capital letter a sentence-final letter, not an initial?

    `vitamin D.` / `type A.` end a sentence; `J. Smith` / `John J. Smith` carry a
    name initial that must not become a fake unit. The word BEFORE the letter
    decides: a lowercase word means the letter closes a sentence (F202).
    """
    m = re.search(r"(\S+)\s+[A-Z]\.$", str(prev or ""))
    if not m:
        return False
    word = m.group(1)
    if re.fullmatch(r"\d+(?:[.,]\d+)?", word):
        # "The samples were stored at 4 C. The mice ...": a numeral cannot be a
        # personal initial (F049).
        return True
    if word.lower() in _CONTENT_INITIAL_LABEL_WORDS:
        # "Vitamin D." / "Group A." close a sentence (F049).
        return True
    if word.lower() in _CONTENT_INITIAL_INTRODUCERS:
        # "written by J. Smith": a name initial, not a sentence end.
        return False
    return any(ch.islower() for ch in word) and word[0].islower()


def _content_sentence_parts(text) -> list:
    """Split one paragraph into sentence units without false boundaries."""
    norm = _deleted_para_norm(text)
    raw_parts, start = [], 0
    # The boundary match CONSUMES a trailing closing quote/[n]/\cite, so that
    # marker stays attached to the sentence it follows instead of being
    # dropped or moved to the next sentence (F053).
    for match in _CONTENT_SENTENCE_END_RE.finditer(norm):
        raw_parts.append(norm[start:match.end()])
        start = match.end()
    raw_parts.append(norm[start:])
    parts = [p.strip() for p in raw_parts if p.strip()]
    merged = []
    for part in parts:
        if not merged:
            merged.append(part)
            continue
        prev = merged[-1]
        merge = False
        if _CONTENT_ABBREV_END_RE.search(prev):
            # `No.` is both the number abbreviation ("No. 5") and an ordinary
            # sentence-final word ("The answer was No."). It continues a unit
            # only into a lowercase word or a digit; before a capitalised
            # sentence start it is a boundary (F202).
            if re.search(r"(?i)\bno\.$", prev) and not re.match(r"[a-z0-9]", part):
                merge = False
            elif re.match(r"[A-Z]", part):
                # A sentence-final citation/abbreviation followed by a
                # capitalised sentence start IS a boundary: `Smith et al. The
                # results ...` used to become one unit, so deleting the second
                # sentence passed the no-deletion gate (F012).
                merge = False
            else:
                merge = True
        if not merge and _CONTENT_INITIAL_END_RE.search(prev):
            merge = bool(re.match(r"[a-z]", part)) or not _initial_is_sentence_final(prev)
        # A part that starts lowercase after a TERMINAL period is a NEW sentence,
        # not a continuation: the abbreviations and single initials that really
        # do continue a unit are handled above (F022). The old unconditional
        # `lowercase -> merge` glued `... was significant. p < 0.05 ...` into one
        # unit, so deleting the p-value sentence only shortened the unit and both
        # the no-deletion gate and the D8 fact gate passed.
        if merge:
            merged[-1] = prev + " " + part
        else:
            merged.append(part)
    return merged


def _markdown_table_data_rows(raw: str, first_line: int) -> list:
    """[(line, "cell | cell")] for the DATA rows of one Markdown table block.

    A whole table used to be one blank-line block with no sentence punctuation,
    so deleting a row left the single table unit above the match threshold
    (F192). The row is the content unit the policy names; the header and the
    separator are structure, not content.
    """
    rows, header_seen = [], False
    for i, line in enumerate(str(raw or "").splitlines()):
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(c and set(c) <= set("-: ") and "-" in c for c in cells):
            header_seen = True
            continue
        if not header_seen:
            header_seen = True          # the first non-separator row is the header
            continue
        row = " | ".join(c for c in cells if c)
        if row:
            rows.append((first_line + i, row))
    return rows


def _content_paragraph_rows(raw: str, first_line: int) -> list:
    """[(line, text, is_row)] for one blank-line block, marker lines removed.

    `is_row` is decided HERE, where the table structure is still visible: a real
    Markdown table block or LaTeX tabular row is a row, while ordinary prose
    that happens to contain a vertical bar (`The mean |t| was 2.1`) is not
    (F187).

    A Markdown `# Methods` or LaTeX `\\section{Methods}` line and its prose are
    one blank-line block. Skipping the block because its FIRST line is a heading
    hid the prose from the policy (a whole paragraph could be deleted without a
    missing unit), so the heading line(s) are dropped and the remainder is
    scanned. The same applies to a leading LaTeX/HTML comment, YAML front matter
    or reference entry. Only a block with no prose left is skipped entirely.
    """
    _nonblank = [ln for ln in str(raw or "").splitlines() if ln.strip()]
    if _nonblank and all(ln.strip().startswith("|") for ln in _nonblank):
        rows = _markdown_table_data_rows(raw, first_line)
        if rows:
            return [(ln, body, True) for ln, body in rows]
    if "\\begin{tabular}" in str(raw or ""):
        # A LaTeX tabular row is a content unit, exactly like a Markdown table
        # row. As one paragraph, deleting a row left a similar paragraph and
        # the fuzzy matcher paired it as a rewrite (F014).
        rows = []
        for i, line in enumerate(str(raw or "").splitlines()):
            cell_line = line.strip()
            if not cell_line or cell_line.startswith(("\\begin", "\\end", "\\hline",
                                                      "\\toprule", "\\midrule",
                                                      "\\bottomrule", "\\cline",
                                                      "\\multicolumn")):
                continue
            cells = [c.strip() for c in cell_line.rstrip("\\").split("&")]
            if len(cells) < 2:
                continue
            row = " | ".join(c for c in cells if c)
            if row:
                rows.append((first_line + i, row))
        if rows:
            return [(ln, body, True) for ln, body in rows]
    norm = _deleted_para_norm(raw)
    if len(norm) < _CONTENT_UNIT_MIN_CHARS and not _short_text_carries_fact(norm):
        return []
    if not _DELETED_PARA_SKIP_RE.match(norm):
        return [(first_line, norm, False)]
    dropped, rest = _strip_nonprose_block(raw)
    if (len(rest) < _CONTENT_UNIT_MIN_CHARS and not _short_text_carries_fact(rest)) \
            or _DELETED_PARA_SKIP_RE.match(rest):
        return []
    return [(first_line + dropped, rest, False)]


def _content_unit_paragraphs_meta(package: Path, skipped: list = None) -> list:
    """[(document, line, paragraph, meta)] for the strict policy's sentence scan.

    The same submission-surface rule as `deletion_audit_paragraphs`, but every
    prose paragraph counts, not only the >=30-character ones the deletion audit
    seeds: a short defective sentence ("This is false.") is still a content
    unit, and the policy must see it. Headings, reference entries, evidence
    areas, workflow scratch, bookkeeping files and files the package's own
    README declares not submitted stay out.

    `meta` carries the structure the sentence splitter would lose: `is_row` for
    a real Markdown/LaTeX/DOCX table row (F187) and `in_references` for a unit
    that sits in the document's reference list (F149).

    `skipped` (when a list is passed) collects the submitted files the scan
    could NOT read (corrupt/oversized). Silently ignoring them made the policy
    unenforced on that file with no warning.
    """
    rows = []
    package = Path(package)
    if not package.is_dir():
        return rows
    _decl, _is_submitted = declared_submission_filter(package)
    _gaps, _links = [], []
    for p in _iter_tree_files(package, gaps=_gaps, symlinks=_links):
        try:
            rel = p.relative_to(package).as_posix()
        except ValueError:
            continue
        if not _is_submitted(rel):
            continue
        top = rel.split("/", 1)[0].lower()
        if top in CORPUS_EXCLUDE_TOP or top in EVIDENCE_DIRNAMES or top == CODE_DIR:
            continue
        if (is_bookkeeping_name(p.name) or _is_aux_doc(p.name)
                or is_non_submitted_readme_name(p.name)
                or is_non_shippable_name(p.name)
                or is_non_manuscript_rel(rel)):
            continue
        ext = p.suffix.lower()
        if ext == ".docx":
            # A Word STYLE heading carries the same structural role the text
            # path strips from `#`/`\section{}`: the text path's
            # `_content_paragraph_rows` drops it, so the DOCX path must too, or
            # a heading edit is reported as added/removed prose (F70).
            paras = _docx_paragraphs_with_styles(p, include_notes=True)
            if paras is None:
                if skipped is not None:
                    skipped.append(rel)
                continue
            in_references = False
            for index, (text, style) in enumerate(paras, 1):
                para = _deleted_para_norm(text)
                if para and _REFERENCE_HEADING_RE.search(para):
                    in_references = True
                elif re.match(r"(?i)^heading\s*\d*$", str(style or "").strip()):
                    in_references = False
                if re.match(r"(?i)^heading\s*\d*$", str(style or "").strip()):
                    continue
                if (len(para) >= _CONTENT_UNIT_MIN_CHARS
                        or _short_text_carries_fact(para)) \
                        and not _DELETED_PARA_SKIP_RE.match(para):
                    rows.append((rel, index, para,
                                 {"is_row": False, "in_references": in_references}))
            # The ROW is the content unit: individual cells are short fragments
            # the >=8-char floor drops (F192). The row shape is known here, so
            # a short row ("9 | 9") is kept as a row rather than dropped by the
            # prose floor before `_content_unit_sentences` can see it (F056).
            for index, trow in enumerate(_docx_table_rows(p), len(paras) + 1):
                para = _deleted_para_norm(trow)
                if para and not _DELETED_PARA_SKIP_RE.match(para):
                    rows.append((rel, index, para,
                                 {"is_row": True, "in_references": in_references}))
        elif ext in (".rtf", ".doc", ".odt"):
            # An editable format this scan cannot parse must not disappear
            # silently: record it so the caller fails closed (F198/F142).
            if skipped is not None:
                skipped.append(rel)
            continue
        elif ext in (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst",
                     ".html", ".htm"):
            text = read_text_bounded(p)
            if text is None:
                if skipped is not None:
                    skipped.append(rel)
                continue
            in_references = False
            for start, para in _text_paragraphs_with_lines(text):
                line = text[:start].count("\n") + 1
                _nonblank = [ln for ln in para.splitlines() if ln.strip()]
                _first = _nonblank[0].strip() if _nonblank else ""
                if _REFERENCE_HEADING_RE.search(_first):
                    in_references = True
                elif re.match(r"(?i)^(?:#{1,6}\s|\\(?:sub)*section)", _first):
                    # A new section ends the reference list.
                    in_references = False
                rows.extend((rel, ln, body,
                             {"is_row": bool(is_row),
                              "in_references": in_references})
                            for ln, body, is_row
                            in _content_paragraph_rows(para, line))
    if skipped is not None:
        # Same accounting as the deletion audit: a submitted file symlink or an
        # unreadable directory is a scan gap, never "no content" (F197).
        skipped.extend(_gaps)
        skipped.extend(_links)
    return rows


def _content_unit_paragraphs(package: Path, skipped: list = None) -> list:
    """[(document, line, paragraph)] -- the historical three-field view.

    `_content_unit_paragraphs_meta` carries the structure the sentence splitter
    needs (`is_row`, `in_references`); callers that only read paragraph text
    keep the established tuple shape.
    """
    return [(rel, line, text)
            for rel, line, text, _meta
            in _content_unit_paragraphs_meta(package, skipped=skipped)]


def _content_unit_sentences(package: Path, skipped: list = None) -> list:
    """[{document,line,text,norm,tokens}] for a package's submitted prose.

    Reads the same prose surfaces as the deletion audit (DOCX through the shared
    visible-paragraph reader). Splitting the paragraph into sentences is what
    catches the benchmark's sentence-level deletion inside a surviving
    paragraph. The old 4-word/18-character floors let a short claim be deleted
    or inserted invisibly; a two-word/8-character floor keeps real short claims
    ("This is false.") while dropping bare fragments.
    """
    units = []
    for rel, line, paragraph, meta in _content_unit_paragraphs_meta(package, skipped=skipped):
        if _is_handoff_marker(paragraph):
            # A hand-off marker can contain an internal sentence boundary
            # ("[AUTHOR TO COMPLETE: Add the grant number. It is printed on the
            # cover sheet.]"). Detect it on the WHOLE paragraph before sentence
            # splitting, or its required removal reads as two deletions (F009).
            sentences = [paragraph]
        else:
            sentences = _content_sentence_parts(paragraph)
        # The row shape comes from the paragraph reader, where the table
        # structure still exists (F187): a prose sentence containing a vertical
        # bar is NOT a table row.
        is_row = bool(meta.get("is_row"))
        for sentence_index, sentence in enumerate(sentences):
            text = re.sub(r"\s+", " ", str(sentence or "")).strip()
            # A TABLE ROW is a structural content unit even when every cell is
            # short (`9 | 9`): the prose character/word floor dropped it, so a
            # fabricated data row could be added under --disable-insertions
            # (F241).
            if len(text) < _CONTENT_UNIT_MIN_CHARS \
                    and not (is_row or _short_text_carries_fact(text)):
                continue
            tokens = re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
            if len(tokens) < _CONTENT_UNIT_MIN_WORDS and not is_row:
                continue
            unit = {"document": rel, "line": int(line or 0), "text": text,
                    "norm": text.lower().strip(), "sentence_index": sentence_index,
                    "tokens": set(tokens),
                    "in_references": bool(meta.get("in_references"))}
            if is_row:
                unit["cells"] = tuple(c.strip() for c in text.split("|"))
            units.append(unit)
    return units


def _content_tokens(unit: dict) -> set:
    """Tokens that carry the STATEMENT: stopwords and one-letter words removed.

    The full-token Jaccard counted the shared function-word frame of two
    unrelated sentences, so "The samples were stored at 4 C." and "The mice
    were housed at 22 C." scored 0.73 and were paired (F086/F002).
    """
    return {str(t) for t in (unit.get("tokens") or ())
            if t not in _CONTENT_MATCH_STOPWORDS and (len(str(t)) > 2
                                                      or str(t).isdigit())}


def _content_unit_similarity(base: dict, cand: dict) -> float:
    """How strongly two units are the same statement (1.0 = identical).

    An in-place correction keeps most of the sentence and scores high; a deleted
    sentence has no counterpart at all. The token Jaccard is the cheap term that
    survives reordering; SequenceMatcher covers a heavy but meaning-preserving
    in-place rewrite. Both are normalized, so case/whitespace are not changes.
    Similarity is computed over CONTENT tokens only: a shared "the/and/were"
    frame is not evidence that two statements are the same.
    """
    if base["norm"] == cand["norm"]:
        return 1.0
    # A table row that gained/lost a CELL is not the same statement, however
    # similar the surviving cells are: removing a measurement column must be
    # reported as a missing row, not "paired as a rewrite" (F013).
    if (base.get("cells") is not None and cand.get("cells") is not None
            and len(base["cells"]) != len(cand["cells"])):
        return 0.0
    bt, ct = _content_tokens(base), _content_tokens(cand)
    if not bt or not ct:
        return 0.0
    inter = len(bt & ct)
    union = len(bt | ct)
    jac = (inter / union) if union else 0.0

    def _ordered(unit):
        words = re.findall(r"[^\W_]+", str(unit.get("norm") or ""), flags=re.UNICODE)
        return " ".join(w for w in words
                        if w not in _CONTENT_MATCH_STOPWORDS
                        and (len(w) > 2 or w.isdigit()))

    bjoin, cjoin = _ordered(base), _ordered(cand)
    ratio = 0.0
    if jac >= 0.25 or bjoin in cjoin or cjoin in bjoin:
        # Preserve the sentence's WORD ORDER: sorting the tokens made unrelated
        # sentences that happen to share a few nouns look nearly identical.
        ratio = difflib.SequenceMatcher(None, bjoin, cjoin).ratio()
    return max(jac, ratio)


def _match_content_unit_pairs(base_units: list, cand_units: list) -> tuple:
    """(unmatched base, unmatched candidate, [(base, candidate), ...]).

    The third element is the set of MATCHED pairs, in no particular order. The
    citation-correction and unit-correction checks need to know which candidate
    sentence corresponds to which base sentence; the other callers only need
    the two unmatched lists and call `_match_content_units`.
    """
    unmatched = set(range(len(cand_units)))
    base_left = []
    pairs = []
    exact = {}
    for j, cand in enumerate(cand_units):
        exact.setdefault(cand["norm"], []).append(j)

    def _slots(units):
        """(id -> sentence slot) by explicit index, else by position per line.

        A multi-sentence paragraph gives every sentence the paragraph's first
        line, so line alone cannot identify the slot. The sentence ordinal is
        the anchor the positional pass needs (F047); constructed units without
        one fall back to their order among same-(document,line) units.
        """
        counts, out = {}, {}
        for unit in units:
            key = (unit.get("document"), unit.get("line"))
            if "sentence_index" in unit:
                out[id(unit)] = unit["sentence_index"]
            else:
                out[id(unit)] = counts.get(key, 0)
                counts[key] = counts.get(key, 0) + 1
        return out

    base_slots = _slots(base_units)
    cand_slots = _slots(cand_units)
    # 1. Global exact pass: every verbatim copy is consumed before any fuzzy
    # claim can steal it.
    for base in base_units:
        hit = next((j for j in exact.get(base["norm"], []) if j in unmatched), None)
        if hit is not None:
            unmatched.discard(hit)
            pairs.append((base, cand_units[hit]))
        else:
            base_left.append(base)
    # 2. Positional-anchor pass: a unit rewritten IN FULL at the same
    #    paragraph/sentence slot is a rewrite, not a deletion + insertion. Token
    #    Jaccard alone marked the benchmark's legitimate full rewrites missing
    #    (F05); a multi-sentence paragraph shares one line, so the sentence
    #    ordinal is the anchor (F047). It is deliberately narrow: the slot is
    #    trusted only when the same paragraph already has a verbatim match (so
    #    the paragraph is demonstrably aligned) AND the two units share real
    #    content; an unrelated single same-line sentence still fails (F001).
    fuzzy_left = []
    _anchors_done = set()
    exact_paragraphs = {(base["document"], base["line"])
                        for base, _cand in pairs}
    for base in base_left:
        same_pos = [j for j in unmatched
                    if cand_units[j]["document"] == base["document"]
                    and cand_units[j]["line"] == base["line"]
                    and cand_slots[id(cand_units[j])] == base_slots[id(base)]]
        if len(same_pos) != 1:
            continue
        cand = cand_units[same_pos[0]]
        shared = _content_tokens(base) & _content_tokens(cand)
        base_keys = _prose_citation_keys(base["text"])
        cand_keys = _prose_citation_keys(cand["text"])
        base_nums = set(re.findall(r"\d+(?:\.\d+)?", base["text"]))
        cand_nums = set(re.findall(r"\d+(?:\.\d+)?", cand["text"]))
        paragraph_aligned = (base["document"], base["line"]) in exact_paragraphs
        similarity = _content_unit_similarity(base, cand)
        # A single shared token, a shared number or mere same-slot position is
        # NOT proof of an in-place rewrite (F002): an unrelated replacement
        # shares "treatment"/"cohort" or one number and used to pass both strict
        # gates. Require a real similarity floor or several content tokens.
        if similarity >= _CONTENT_UNIT_MATCH \
                or (base_keys & cand_keys) \
                or (len(shared) >= 2 and similarity >= 0.35) \
                or (paragraph_aligned and similarity >= 0.35) \
                or (base_nums & cand_nums and similarity >= 0.40):
            unmatched.discard(same_pos[0])
            pairs.append((base, cand))
            _anchors_done.add(id(base))
    base_left = [b for b in base_left if id(b) not in _anchors_done]
    # 3. Greedy longest-first fuzzy pass over the leftovers.
    for base in sorted(base_left, key=lambda u: -len(u["tokens"])):
        best_j, best_score = None, 0.0
        for j in list(unmatched):
            score = _content_unit_similarity(base, cand_units[j])
            if score > best_score:
                best_j, best_score = j, score
        if best_j is not None and best_score >= _CONTENT_UNIT_MATCH:
            unmatched.discard(best_j)
            pairs.append((base, cand_units[best_j]))
        else:
            fuzzy_left.append(base)
    return fuzzy_left, [cand_units[j] for j in sorted(unmatched)], pairs


def _match_content_units(base_units: list, cand_units: list) -> tuple:
    """(unmatched base units, unmatched candidate units) of one package pair.

    One-to-one matching: each base sentence can claim at most one candidate
    sentence, so duplicating a sentence does not hide a deletion and splitting
    one sentence into two leaves the second part as an insertion.

    A GLOBAL exact-match pass runs before any fuzzy matching. The old
    per-base loop sorted by token count, so a longer base sentence could claim a
    shorter base sentence's exact copy by similarity and leave the shorter one
    reported missing; the docstring's exact-first guarantee was false. After
    the exact pass, fuzzy matching is greedy longest-first over what remains.
    """
    missing, added, _pairs = _match_content_unit_pairs(base_units, cand_units)
    return missing, added


def _content_unit_example(unit: dict) -> str:
    text = str(unit.get("text") or "")
    if len(text) > 160:
        text = text[:157] + "..."
    return f"{unit.get('document')}:{unit.get('line')} {text!r}"


_CONTENT_HANDOFF_MARKER_RE = re.compile(
    r"(?is)^\s*\[AUTHOR TO COMPLETE:[^\]]*\]\s*$")
_CITATION_RE = re.compile(
    r"\\[a-zA-Z]*cite[a-zA-Z]*\s*(?:\[[^\]]*\]\s*)*\{([^{}]*)\}")
_BIB_ENTRY_RE = re.compile(r"@\w+\s*\{\s*([^,\s]+)\s*,")
# A `.bbl` bibliography defines its keys with `\bibitem{key}` (the optional
# label is consumed first). Recognising only BibTeX syntax left a `.bbl`-only
# package with no bibliography keys, so a legitimate citation-key correction
# was reported as a new citation (F081).
_BBL_ENTRY_RE = re.compile(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")


def _bib_keys_in_text(text) -> set:
    keys = {m.group(1).strip() for m in _BIB_ENTRY_RE.finditer(text or "")}
    keys.update(m.group(1).strip() for m in _BBL_ENTRY_RE.finditer(text or ""))
    return keys
# MARKDOWN/DOCX manuscripts cite in prose, not with `\cite`: an author-year
# call-out `(Smith, 2020)` / `Smith et al. (2020)` is the same citation unit.
# Recognising only LaTeX made the strict insertion gate unable to see a new
# narrative citation at all (F03).
_AUTHOR_YEAR_PAREN_GROUP_RE = re.compile(r"\(([^()]*)\)")
_AUTHOR_YEAR_PAREN_RE = re.compile(
    r"(?P<a>[A-Z][A-Za-z'\u2019.\-]+)"
    r"(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z'\u2019.\-]+))?"
    r"\s*,\s*(?P<y>(?:19|20)\d{2})[a-z]?")
_AUTHOR_YEAR_NARRATIVE_RE = re.compile(
    r"\b(?P<a>[A-Z][A-Za-z'\u2019.\-]+)"
    # A bare `Word (YYYY)` is ordinary prose ("Baseline (2019) values ...",
    # "However (2019) ..."), not a citation (F008). Require a real narrative
    # citation cue: `et al.` or a second named author.
    r"(?:\s+et\s+al\.?|\s+and\s+[A-Z][A-Za-z'\u2019.\-]+)"
    r"\s*\((?P<y>(?:19|20)\d{2})[a-z]?\)")


def _prose_citation_keys(text) -> set:
    """Citation keys one text states: LaTeX `\\cite` AND author-year call-outs."""
    keys = set()
    text = str(text or "")
    for m in _CITATION_RE.finditer(text):
        keys.update(k.strip() for k in m.group(1).split(",") if k.strip())
    for group in _AUTHOR_YEAR_PAREN_GROUP_RE.finditer(text):
        for m in _AUTHOR_YEAR_PAREN_RE.finditer(group.group(1)):
            keys.add(f"{m.group('a').lower()}{m.group('y')}")
    for m in _AUTHOR_YEAR_NARRATIVE_RE.finditer(text):
        keys.add(f"{m.group('a').lower()}{m.group('y')}")
    return keys


def _is_handoff_marker(text) -> bool:
    """True when a content unit is exactly an author hand-off marker."""
    return bool(_CONTENT_HANDOFF_MARKER_RE.match(str(text or "")))


def _citation_keys(package: Path, include_bibliography: bool = True) -> set:
    """Citation keys the package's submitted prose and .bib/.bbl entries name.

    The same submission surface as the prose scan: a citation in `code/`, an
    evidence area, a scratch file or a file the package's README declares not
    submitted is not a manuscript insertion.

    `include_bibliography=False` returns the PROSE citation occurrences only.
    The insertion check must use that form: a key that already sits in the
    package's `.bib` but is cited nowhere in the base is still a NEW citation
    when the candidate starts citing it, and the union with the `.bib` entry
    keys hid exactly that insertion (F31).
    """
    keys = set()
    package = Path(package)
    _decl, _is_submitted = declared_submission_filter(package)
    for p in _iter_tree_files(package):
        try:
            rel = p.relative_to(package).as_posix()
        except ValueError:
            continue
        if not _is_submitted(rel):
            continue
        top = rel.split("/", 1)[0].lower()
        if top in CORPUS_EXCLUDE_TOP or top in EVIDENCE_DIRNAMES or top == CODE_DIR:
            continue
        if (is_bookkeeping_name(p.name) or _is_aux_doc(p.name)
                or is_non_submitted_readme_name(p.name)
                or is_non_shippable_name(p.name)
                or is_non_manuscript_rel(rel)):
            continue
        ext = p.suffix.lower()
        if ext in (".md", ".markdown", ".txt", ".tex", ".ltx", ".rst", ".html",
                   ".htm", ".bib", ".bbl"):
            text = read_text_bounded(p)
        elif ext == ".docx":
            text = "\n".join(_docx_paragraphs(p) or [])
        else:
            continue
        if not text:
            continue
        if ext not in (".bib", ".bbl"):
            # `\cite{...}` AND author-year call-outs: the manuscript's own
            # citation syntax is what the prose compares (F03).
            keys.update(_prose_citation_keys(text))
        if include_bibliography and ext in (".bib", ".bbl"):
            keys.update(_bib_keys_in_text(text))
    return keys


# A `thebibliography` list defines its keys in the manuscript's own .tex: the
# documented in-place citation correction must find them there, not only in a
# separate .bib/.bbl (F125).
_TEX_BIBITEM_RE = re.compile(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
# Prose/database surfaces that may DEFINE a bibliography key.
_BIBLIOGRAPHY_SURFACES = (".bib", ".bbl", ".tex", ".ltx", ".md", ".markdown",
                           ".txt", ".rst", ".html", ".htm")


def _bibliography_keys(package: Path) -> set:
    """Keys the package's submitted bibliography DEFINES.

    `.bib`/`.bbl` entries are read by their database syntax; a rendered
    `thebibliography` list (`\bibitem{...}`) in a submitted .tex is read as
    well. Without the latter, correcting a cited key whose only definition is
    its `\bibitem` could never pass the insertion gate (F125).
    """
    keys = set()
    package = Path(package)
    _decl, _is_submitted = declared_submission_filter(package)
    for p in _iter_tree_files(package):
        try:
            rel = p.relative_to(package).as_posix()
        except ValueError:
            continue
        ext = p.suffix.lower()
        if not _is_submitted(rel) or ext not in _BIBLIOGRAPHY_SURFACES:
            continue
        top = rel.split("/", 1)[0].lower()
        if top in CORPUS_EXCLUDE_TOP or top in EVIDENCE_DIRNAMES or top == CODE_DIR:
            continue
        if (is_bookkeeping_name(p.name) or _is_aux_doc(p.name)
                or is_non_submitted_readme_name(p.name)
                or is_non_shippable_name(p.name)
                or is_non_manuscript_rel(rel)):
            continue
        text = read_text_bounded(p)
        if not text:
            continue
        if ext in (".bib", ".bbl"):
            keys.update(_bib_keys_in_text(text))
        else:
            keys.update(m.group(1).strip() for m in _TEX_BIBITEM_RE.finditer(text))
    return keys


def _citation_removed_keys(base_package: Path, candidate_package: Path) -> set:
    """Citation keys a MATCHED content unit loses with no replacement.

    The citation gate compared only new keys; deleting a supporting citation
    from a surviving sentence passed --disable-deletions (F006). A key replaced
    by a different key in the same unit is the documented correction.
    """
    removed = set()
    try:
        pairs = _match_content_unit_pairs(
            _content_unit_sentences(base_package),
            _content_unit_sentences(candidate_package))[2]
    except Exception:                                                 # noqa: BLE001
        return removed
    # A key stays available when it is still cited ANYWHERE in the delivered
    # prose. A legitimate sentence split moves the call-out into the second new
    # unit, so the first matched pair looks like a loss although the citation
    # survives; only a key gone from the whole package is a deletion (F124).
    try:
        package_keys = _citation_keys(candidate_package, include_bibliography=False)
    except Exception:                                                 # noqa: BLE001
        package_keys = set()
    for base, cand in pairs:
        gone = _prose_citation_keys(base["text"]) - _prose_citation_keys(cand["text"])
        new = _prose_citation_keys(cand["text"]) - _prose_citation_keys(base["text"])
        if gone and not new:
            removed |= (gone - package_keys)
    return removed


def _citation_correction_keys(base_package: Path, candidate_package: Path) -> set:
    """New keys that SUBSTITUTE for a base key inside the same content unit.

    A wrong `\\cite{smith2020}` corrected to `\\cite{smith2021}` is an in-place
    repair: the sentence survives and the same matched unit loses one key as it
    gains another. The old gate computed only `candidate - base`, so the
    corrected key was indistinguishable from an added citation and the
    documented repair could never pass (F02). A key added on top of the keys the
    unit already carried is still an insertion, and the replacement must be
    defined by the candidate package's own bibliography.
    """
    _m, _a, pairs = _match_content_unit_pairs(
        _content_unit_sentences(base_package),
        _content_unit_sentences(candidate_package))
    bib_keys = _bibliography_keys(candidate_package)
    allowed = set()
    for base, cand in pairs:
        base_keys = _prose_citation_keys(base["text"])
        cand_keys = _prose_citation_keys(cand["text"])
        gone = base_keys - cand_keys
        new = cand_keys - base_keys
        if not gone or not new:
            continue
        # One substitution per disappeared key; an extra key is an addition.
        allowed.update([k for k in sorted(new) if k in bib_keys][:len(gone)])
    return allowed


def restrip_after_backfill(ctx, rec: dict, package: Path, warns: list = None) -> None:
    """Re-run the PKG-2 strip when BACKFILL restored a dropped base file.

    `_format_fix_stage_package` strips before `backfill_missing_files` runs. A
    restored base file can carry the very dangling reference the strip already
    removed from the rest of the package, and nothing re-scanned it: the final
    package could ship a pointer at an area the submission does not carry. Only
    a backfill that actually restored a file needs the second pass; its removals
    are merged into the same history, never overwriting the first pass's.
    """
    if not isinstance(rec, dict) or not ((rec.get("backfill") or {}).get("restored")):
        return
    try:
        _new = strip_dangling_references_in_dir(
            Path(package), submission_not_carried_areas(ctx), rec.get("id") or "stage",
            warns=warns)
        rec["reference_strip"] = merge_reference_strips(
            rec.get("reference_strip"), _new)
    except Exception as e:                                            # noqa: BLE001
        if warns is not None:
            warns.append(f"PKG-2: the post-backfill dangling-reference re-scan could not "
                         f"run ({type(e).__name__}: {e}); the restored file is reported, "
                         f"not repaired")


def pipeline_removed_sentences(rec: dict, with_document: bool = False) -> list:
    """Sentences THIS orchestrator removed for packaging (PKG-2), verbatim.

    The dangling-reference pass is a required submission-surface repair (AGENTS
    rule 9): it deletes the sentence that points at an area the package does not
    ship. Under the strict content-edit policy that deletion is NOT the
    session's action, and a retry could never restore it -- the reference would
    still dangle. The policy comparison therefore exempts exactly the sentences
    the pipeline recorded as removed, so the run fails only for edits the
    session made.

    With `with_document=True` each item is `(document, sentence)`: an exemption
    is then keyed to the file it was removed from, so the same sentence elsewhere
    is not whitelisted.
    """
    out = []
    strip = rec.get("reference_strip") if isinstance(rec, dict) else None
    if not isinstance(strip, dict):
        return out
    for entry in strip.get("files") or []:
        if isinstance(entry, dict):
            document = str(entry.get("file") or "")
            for s in (entry.get("removed") or []):
                if str(s).strip():
                    out.append((document, str(s)) if with_document else str(s))
    return out


# Retained share of the base unit's CONTENT tokens required by
# `--match-rewrites-by-content-retention`. The hard guard is the number set: EVERY
# number the base prints must survive in the candidate, so the share only
# has to stop a rewritten sentence that lost its subject or claim. 0.50
# accepts a faithful rephrasing and still rejects a rewrite that dropped
# most of the statement (the 2026-11-28 canopy rewrite retains 0.29 and
# loses its `14`, so it fails on both tests).
_IN_PLACE_RETENTION = 0.50


def _content_unit_numbers(unit: dict) -> set:
    """Every number the unit prints (a lost count is a lost fact)."""
    return set(re.findall(r"\d+(?:\.\d+)?", str(unit.get("norm") or "")))


def _retention_rewrite_pairs(missing: list, cand_units: list,
                             taken: set) -> list:
    """(base, candidate) pairs where a heavy rewrite kept the base's facts.

    Used only under `--match-rewrites-by-content-retention`. A candidate counts as the
    in-place rewrite of a base unit when it is in the SAME document, keeps
    EVERY number of the base (a lost count, value, unit or year is a
    deletion), and retains at least `_IN_PLACE_RETENTION` of the base's
    content tokens. It is deliberately stricter about facts than the
    similarity floor: the mode exists so a faithful paraphrase is not reported
    as a deletion, not so a lossy rewrite can pass.

    `taken` is a set of `id()`s of candidate units already paired by the
    similarity matcher; one candidate may serve at most one base unit.
    """
    pairs = []
    used = set(taken)
    for base in missing:
        base_tokens = _content_tokens(base)
        base_numbers = _content_unit_numbers(base)
        if not base_tokens:
            continue
        best = None
        for cand in cand_units:
            if id(cand) in used:
                continue
            if cand.get("document") != base.get("document"):
                continue
            # A table row is a STRUCTURAL unit: a row that gained or lost a
            # cell is not the same statement, however much text it keeps
            # (`_content_unit_similarity` makes the same call). Pairing it here
            # would let a removed measurement column pass as a rewrite.
            if (base.get("cells") is not None
                    or cand.get("cells") is not None):
                if (base.get("cells") is None
                        or cand.get("cells") is None
                        or len(base["cells"]) != len(cand["cells"])):
                    continue
            # A heavy rewrite stays where its unit was: the same paragraph is
            # the claim. A document-wide match would let one surviving
            # paragraph mask a deleted near-duplicate elsewhere (the 2026-11-28
            # brief has repeated "The deposited ..." count sentences).
            try:
                drift = abs(int(cand.get("line") or 0) - int(base.get("line") or 0))
            except (TypeError, ValueError):
                drift = 0
            if drift > 3:
                continue
            if base_numbers and not base_numbers <= _content_unit_numbers(cand):
                continue
            shared = base_tokens & _content_tokens(cand)
            retention = len(shared) / len(base_tokens)
            if retention >= _IN_PLACE_RETENTION and (
                    best is None or retention > best[0]):
                best = (retention, cand)
        if best is not None:
            used.add(id(best[1]))
            pairs.append((base, best[1]))
    return pairs


def content_edit_problems(ctx, base_package: Path, candidate_package: Path,
                          stage: str = "", exempt_removed=None,
                          insertions_allowed=None, deletions_allowed=None,
                          prefer_rewrite=None, soft_deletions=None,
                          content_retention_flag=None) -> list:
    """Fail a package that inserts/deletes content against the active policy.

    Returns [] immediately when both kinds are enabled and no deletion mode is
    on: the default pipeline does no extra work and behaves exactly as before.
    With `--enable-soft-deletions` it also runs with both kinds enabled, but
    only the deletions of the documented removable units are accepted. The
    check is only about the delivered PACKAGE (a sentence's presence), never
    about how the agent described the edit, so a correct in-place repair
    passes.

    `exempt_removed` is a list of sentences the orchestrator itself removed
    before this check (the PKG-2 dangling-reference repair). They are excluded
    from the deleted set: the policy constrains the session, not the pipeline's
    own required packaging pass. An item may also be a `(document, sentence)`
    pair, which exempts only that file's copy (a pipeline removal in one file
    must not whitelist the same sentence deleted from another).

    The prompt's author hand-off exception and its readme/off cleanup rule are
    honoured mechanically: a marker inserted under `author_to_complete:
    document` is allowed, and a marker the base carries is exempt from the
    deletion comparison under `readme`/`off` (the placeholder rule requires its
    removal there).

    `soft_deletions` is the MIDDLE policy: both kinds stay enabled, but
    only the documented removable units may disappear (a duplicate whose other
    copy survives, a leaked prompt/instruction, a placeholder, an internal
    artifact, or the orchestrator's own pointer removal). A unit that carries a
    claim is corrected in place; deleting it fails the attempt. This is what
    `--enable-soft-deletions` sets; it is off by default.
    """
    insert = (insertions_enabled(ctx) if insertions_allowed is None
              else bool(insertions_allowed))
    delete = (deletions_enabled(ctx) if deletions_allowed is None
              else bool(deletions_allowed))
    prefer = (prefer_rewrite_over_deletion(ctx) if prefer_rewrite is None
              else bool(prefer_rewrite))
    # `soft_deletions_allowed`, not the same-named helper: this
    # function's own parameter shadows the module-level reader.
    removable = (soft_deletions_allowed(ctx)
                 if soft_deletions is None
                 else bool(soft_deletions))
    scope = "none" if not delete else ("removable" if removable else "all")
    if insert and scope == "all":
        return []
    base_package, candidate_package = Path(base_package), Path(candidate_package)
    if not base_package.is_dir() or not candidate_package.is_dir():
        # A missing package must not read as a clean pass: the policy's whole
        # job is to compare delivered content, and returning [] here disabled
        # it silently (F135). Report it and let the caller's other gates fail
        # the attempt.
        missing = [str(p) for p in (base_package, candidate_package) if not p.is_dir()]
        return [f"{stage or 'content policy'}: the strict content policy cannot be applied -- "
                f"package director{'y is' if len(missing) == 1 else 'ies are'} missing: "
                f"{', '.join(missing)}"]
    label = f"{stage}: " if stage else ""
    # Exemptions are CONSUMED one-to-one, never treated as a set: a package
    # that legitimately removed one of two identical sentences must not have
    # the second, session-deleted copy whitelisted by the same record (F28).
    exempt_text = Counter()
    exempt_document = Counter()
    for s in (exempt_removed or ()):
        if isinstance(s, (tuple, list)) and len(s) == 2:
            doc, sentence = s
            if str(sentence or "").strip():
                exempt_document[(str(doc), _deleted_para_norm(sentence).lower())] += 1
        elif str(s or "").strip():
            exempt_text[_deleted_para_norm(s).lower()] += 1
    mode = author_to_complete_mode_of(ctx)
    allow_marker_insert = mode == "document"
    allow_marker_delete = mode in ("readme", "off")
    skipped = []
    cand_all = _content_unit_sentences(candidate_package, skipped=skipped)
    cand_marker_norms = [u["norm"] for u in cand_all if _is_handoff_marker(u["text"])]
    cand_units = [u for u in cand_all
                  if not (allow_marker_insert and _is_handoff_marker(u["text"]))]
    base_units = []
    for u in _content_unit_sentences(base_package, skipped=skipped):
        if exempt_text.get(u["norm"], 0) > 0:
            exempt_text[u["norm"]] -= 1
            continue
        doc_key = (u["document"], u["norm"])
        if exempt_document.get(doc_key, 0) > 0:
            exempt_document[doc_key] -= 1
            continue
        if _is_handoff_marker(u["text"]):
            if allow_marker_delete:
                # The placeholder rule REQUIRES the removal in readme/off.
                continue
            if allow_marker_insert and u["norm"] in cand_marker_norms:
                # A marker retained by BOTH sides is not a missing unit: match
                # it against the candidate markers that were filtered out, so
                # document mode's inserted/kept placeholders do not read as a
                # deletion (F201). A marker present only in the base stays in
                # the comparison and remains a deletion (F17).
                cand_marker_norms.remove(u["norm"])
                continue
        base_units.append(u)
    # The exemption list is consumed ABOVE. Hand the soft-deletion helper only
    # the leftovers: re-applying the raw list let it excuse the same removal a
    # second time, so the second identical copy of a sentence could be deleted
    # with no signal (F004).
    remaining_exempt = [norm for norm, count in exempt_text.items()
                        for _ in range(count)]
    remaining_exempt += [(doc, norm)
                         for (doc, norm), count in exempt_document.items()
                         for _ in range(count)]
    missing, added, matched_pairs = _match_content_unit_pairs(base_units,
                                                              cand_units)
    # A reference-entry correction the entry comparator accepted (ratio >=
    # 0.80) must not be re-reported as a missing+added prose unit: the two
    # comparators disagreed, so a legitimate author/year fix failed both strict
    # flags (F126). Only the paired entries are excluded; an unpaired
    # fabrication/removal stays visible.
    try:
        ref_pairs, _ref_added, _ref_removed = _reference_entry_corrections(
            base_package, candidate_package)
    except Exception:                                                 # noqa: BLE001
        ref_pairs = []

    def _drop_corrected_units(units, entries):
        if not ref_pairs or not entries:
            return units
        kept = []
        for unit in units:
            norm = _deleted_para_norm(unit.get("text")).lower()
            # Only a unit that IS part of the reference list can be covered by
            # a corrected entry: an ordinary prose sentence that happens to be
            # a substring of some bibliography entry used to be dropped too
            # (F149).
            if (len(norm) >= _DELETED_PARA_MIN
                    and unit.get("in_references")
                    and any(norm in e for e in entries)):
                continue
            kept.append(unit)
        return kept

    if ref_pairs:
        missing = _drop_corrected_units(missing, [old for old, _new in ref_pairs])
        added = _drop_corrected_units(added, [new for _old, new in ref_pairs])
    match_retention = (
        match_rewrites_by_content_retention(ctx)
        if content_retention_flag is None
        else bool(content_retention_flag))
    if match_retention and missing and scope != "none":
        # A faithful heavy rewrite keeps the unit's facts even when its wording
        # changed too much for the similarity floor. Pair it here so the
        # postcheck reports a deletion only when a fact really went missing.
        taken = {id(cand) for _base, cand in matched_pairs}
        extra = _retention_rewrite_pairs(missing, cand_units, taken)
        if extra:
            paired_bases = {id(base) for base, _cand in extra}
            paired_cands = {id(cand) for _base, cand in extra}
            missing = [unit for unit in missing if id(unit) not in paired_bases]
            added = [unit for unit in added if id(unit) not in paired_cands]
    problems = []
    # THE MIDDLE POLICY: a removal is allowed only for a documented removable
    # unit. The matcher consumes copies one-to-one, so a surviving duplicate is
    # not in `missing` only for the copy it matched; the second base occurrence
    # of an identical sentence is still listed and its norm is in the candidate.
    policy_name = ("--disable-deletions" if scope == "none"
                   else "--enable-soft-deletions")
    if scope == "removable" and missing:
        missing = soft_deletion_missing_units(
            missing, cand_units, remaining_exempt,
            allow_marker_delete=allow_marker_delete)
    if skipped:
        names = ", ".join(sorted(set(skipped))[:6])
        problems.append(
            f"{label}{len(set(skipped))} submitted file(s) could not be scanned for the "
            f"content-edit policy (corrupt, oversized or unreadable): {names}"
            + (" ..." if len(set(skipped)) > 6 else "")
            + ". The policy is UNENFORCED on those files; repair or remove them before retrying.")
    if scope != "all" and missing:
        if scope == "removable":
            problems.append(
                f"{label}{len(missing)} content unit(s) present in the base are MISSING from the "
                f"delivered package although --enable-soft-deletions is in force. This mode "
                f"allows removing only a duplicate whose other copy survives, a leaked "
                f"prompt/instruction, a placeholder, an internal artifact, a merge-covered "
                f"unit or the pipeline's own pointer; the unit(s) below carry content, so "
                f"correct them IN PLACE with the "
                f"right value (a deletion is not a repair) or record the finding "
                f"`manual-required` and leave the unit in the package: "
                + "; ".join(_content_unit_example(u) for u in missing[:5])
                + (" ..." if len(missing) > 5 else ""))
        elif prefer:
            problems.append(
                f"{label}{len(missing)} content unit(s) present in the base are MISSING from the "
                f"delivered package although {policy_name} is in force. REWRITE the "
                f"missing unit in place rather than recording it as manual-required while an "
                f"honest rewrite exists (a deletion is not a repair): "
                + "; ".join(_content_unit_example(u) for u in missing[:5])
                + (" ..." if len(missing) > 5 else ""))
        else:
            problems.append(
                f"{label}{len(missing)} content unit(s) present in the base are MISSING from the "
                f"delivered package although {policy_name} is in force (a deletion is not a "
                f"repair): " + "; ".join(_content_unit_example(u) for u in missing[:5])
                + (" ..." if len(missing) > 5 else ""))
    if not insert and added:
        problems.append(
            f"{label}{len(added)} content unit(s) in the delivered package have NO counterpart "
            f"in the base although --disable-insertions is in force: "
            + "; ".join(_content_unit_example(u) for u in added[:5])
            + (" ..." if len(added) > 5 else "")
            + ". Correct the existing unit in place instead of adding prose; if a finding can "
              "only be resolved by new text, record it as manual-required/unable and leave the "
              "unit unchanged.")
    if scope != "all":
        removed_cites = _citation_removed_keys(base_package, candidate_package)
        if removed_cites:
            problems.append(
                f"{label}{len(removed_cites)} citation key(s) disappeared from a surviving "
                f"statement although {policy_name} is in force (a removed citation is "
                f"a deletion): " + ", ".join(sorted(removed_cites)[:8])
                + (" ..." if len(removed_cites) > 8 else "")
                + ". Restore the citation, or replace it with the corrected key in place.")
    ref_added, ref_removed = _reference_entry_changes(base_package, candidate_package)
    if not insert and ref_added:
        problems.append(
            f"{label}{len(ref_added)} reference entr{'y' if len(ref_added) == 1 else 'ies'} "
            f"appeared in the delivered bibliography although --disable-insertions is in "
            f"force: " + "; ".join(x[:120] for x in ref_added[:3])
            + (" ..." if len(ref_added) > 3 else "")
            + ". A reference entry is a content unit; add it only through the documented "
              "correction route.")
    if scope != "all" and ref_removed:
        problems.append(
            f"{label}{len(ref_removed)} reference entr{'y' if len(ref_removed) == 1 else 'ies'} "
            f"present in the base bibliography are MISSING although {policy_name} is in "
            f"force: " + "; ".join(x[:120] for x in ref_removed[:3])
            + (" ..." if len(ref_removed) > 3 else "")
            + ". A removed reference is a deletion; restore it or replace it in place.")
    if not insert:
        new_keys = (_citation_keys(candidate_package, include_bibliography=False)
                    - _citation_keys(base_package, include_bibliography=False))
        if new_keys:
            # A key that REPLACES a base key in the same content unit is a
            # correction (F02), not a new citation: the documented in-place
            # repair of a wrong reference must be able to pass.
            new_keys = new_keys - _citation_correction_keys(
                base_package, candidate_package)
        if new_keys:
            problems.append(
                f"{label}{len(new_keys)} new citation key(s) are in the delivered package "
                f"although --disable-insertions is in force (a new citation is an insertion): "
                + ", ".join(sorted(new_keys)[:8])
                + (" ..." if len(new_keys) > 8 else ""))
    return problems


# ---------------------------------------------------------------------
# FACT SURVIVAL (shared rule D8) -- enforced in BOTH content-edit modes
# The content-edit switches decide whether a content UNIT may disappear; they
# do not decide whether a FACT may. The revise/rewrite/integrate prompts
# already require a wrong value, name, definition or claim to be repaired by
# writing the correct fact, never by removing the sentence that carries it,
# and the pipeline's own contract is that nothing in the delivered package may
# be worse than the base. Prompt text alone did not hold: a review finding that
# calls a paragraph redundant, procedural, orphaned or corrupted can still be
# carrying a value the manuscript needs (a count, a measurement, an
# identifier), and a deletion then removes the only carrier while every
# finding is reported as resolved and the audit reports "no fact is lost".
# This layer makes the rule mechanical without knowing any finding kind: a base
# sentence that has no counterpart in the delivered package may not take a
# numeric or identifier fact with it. A value that genuinely should go is
# recorded as manual-required, which is what the manual list is for; it is
# never dropped silently. It runs in the PERMISSIVE mode too -- that is the
# mode with no unit-level check, and the mode where a deletion is allowed
# precisely because it is supposed to be redundant.
# ---------------------------------------------------------------------
_FACT_SURVIVAL_NUMBER_RE = re.compile(
    r"(?<![\w.])(?P<sign>[+\-\u2212])?\d[\d,]*(?:\.\d+)?"
    r"(?:[eE][+\-]?\d+)?(?!\w|\.\d)")
_FACT_SURVIVAL_IDENT_RE = re.compile(
    r"(?i)(?:https?://[^\s)>]+|doi:\s*10\.[^\s,;)]+|10\.\d{4,9}/[^\s,;)]+|"
    r"orcid[:\s]+\d[\dX-]+|"
    # A contact e-mail is a fact: hiding it (w:vanish) leaves the visible
    # sentence otherwise unchanged, so only this class can report its loss
    # (F129). The address pattern is the one the e-mail gate itself uses.
    r"[A-Za-z0-9][A-Za-z0-9._%+\-]*@[A-Za-z0-9](?:[A-Za-z0-9.\-]*[A-Za-z0-9])?"
    r"\.[A-Za-z]{2,}|"
    r"accession(?:\s+(?:number|no\.?|id))?\s*[:\s]\s*"
    r"(?P<accession>[A-Za-z0-9][A-Za-z0-9._\-]*))")
# A measurement unit printed immediately after a value is part of the FACT: 55
# mg and 55 ml are different measurements, and a deletion that changes only the
# unit was reported as "value survived" (F07). Only recognised unit spellings
# qualify, so an ordinary following word ("55 of the animals") leaves the value
# unit-free instead of inventing a unit. The table therefore has to carry the
# STANDARD units a paper prints -- an unrecognised unit made the value unitless
# and a `2500 kcal` -> `2500 kJ` rewrite passed with no message (F019) -- while
# still refusing to read an ordinary word as a unit.
_FACT_SURVIVAL_UNIT_RE = re.compile(
    r"^[ \t]*(?P<unit>%|\u2030|\u00b0C|\u00b0F|[A-Za-z\u00b5\u03bc][A-Za-z0-9\u00b5\u03bc]*"
    r"(?:/[A-Za-z0-9\u00b5\u03bc]+)?)")
_FACT_SURVIVAL_UNITS = frozenset("""
% \u2030 \u00b0C \u00b0F
m cm mm um \u00b5m nm km ft yd mi
g mg ug \u00b5g ng pg kg
L l mL ml uL \u00b5L \u00b5l \u03bcl cL dL nL
M mM uM \u00b5M nM pM mol mmol umol \u00b5mol nmol pmol
s ms us \u00b5s ns min h hr hrs d day days wk week weeks mo month months yr year years
Pa kPa MPa GPa Hz kHz MHz GHz V mV kV W kW MW A mA uA \u00b5A J kJ MJ
kcal cal Torr torr mmHg cmH2O bar atm psi
IU U ppm ppb ppt eq mEq Osm mOsm dB Gy mGy Sv mSv Bq Ci
Da kDa bp kb Mb Gb nt rpm
""".split())
# Equivalent spellings/case of the SAME unit are one measurement (F07/R01):
# `55 ml` and `55 mL`, `55 hr` and `55 h`, `55 mg` and `55 milligrams` are the
# same fact. Genuinely case-distinct units (`m`/`M`, `mg`/`Mg`) are absent from
# this table, so they stay distinct keys.
_FACT_SURVIVAL_UNIT_ALIASES = {
    # Volume
    "ml": ("ml", "mL", "milliliter", "milliliters", "millilitre", "millilitres"),
    "ul": ("ul", "uL", "\u00b5L", "\u03bcL", "\u00b5l", "\u03bcl",
           "microliter", "microliters", "microlitre", "microlitres"),
    "l": ("l", "L", "liter", "liters", "litre", "litres"),
    "dl": ("dl", "dL", "deciliter", "deciliters", "decilitre", "decilitres"),
    "cl": ("cl", "cL", "centiliter", "centiliters", "centilitre", "centilitres"),
    "nl": ("nl", "nL", "nanoliter", "nanoliters", "nanolitre", "nanolitres"),
    # Length
    "m": ("m", "meter", "meters", "metre", "metres"),
    "cm": ("cm", "centimeter", "centimeters", "centimetre", "centimetres"),
    "mm": ("mm", "millimeter", "millimeters", "millimetre", "millimetres"),
    "um": ("um", "\u00b5m", "\u03bcm", "micrometer", "micrometers",
           "micrometre", "micrometres"),
    "nm": ("nm", "nanometer", "nanometers", "nanometre", "nanometres"),
    "km": ("km", "kilometer", "kilometers", "kilometre", "kilometres"),
    "ft": ("ft", "foot", "feet"),
    # Mass
    "g": ("g", "gram", "grams", "gramme", "grammes"),
    "mg": ("mg", "milligram", "milligrams", "milligramme", "milligrammes"),
    "ug": ("ug", "\u00b5g", "\u03bcg", "microgram", "micrograms",
           "microgramme", "microgrammes"),
    "kg": ("kg", "kilogram", "kilograms", "kilogramme", "kilogrammes"),
    "ng": ("ng", "nanogram", "nanograms"),
    "pg": ("pg", "picogram", "picograms"),
    # Time
    "h": ("h", "hr", "hrs", "hour", "hours"),
    "s": ("s", "sec", "secs", "second", "seconds"),
    "ms": ("ms", "millisecond", "milliseconds"),
    "us": ("us", "\u00b5s", "\u03bcs", "microsecond", "microseconds"),
    "ns": ("ns", "nanosecond", "nanoseconds"),
    "min": ("min", "mins", "minute", "minutes"),
    "d": ("d", "day", "days"),
    "wk": ("wk", "week", "weeks"),
    "mo": ("mo", "month", "months"),
    "yr": ("yr", "year", "years"),
    # Amount of substance / concentration
    "mol": ("mol", "mole", "moles"),
    "mmol": ("mmol", "millimole", "millimoles"),
    "umol": ("umol", "\u00b5mol", "\u03bcmol", "micromole", "micromoles"),
    "nmol": ("nmol", "nanomole", "nanomoles"),
    "pmol": ("pmol", "picomole", "picomoles"),
    "M": ("M", "molar"),
    "mM": ("mM", "millimolar"),
    "uM": ("uM", "\u00b5M", "\u03bcM", "micromolar"),
    "nM": ("nM", "nanomolar"),
    # Pressure / frequency / electricity / energy / power
    "Pa": ("Pa", "pascal", "pascals"),
    "kPa": ("kPa", "kilopascal", "kilopascals"),
    "MPa": ("MPa", "megapascal", "megapascals"),
    "GPa": ("GPa", "gigapascal", "gigapascals"),
    "Hz": ("Hz", "hertz"),
    "kHz": ("kHz", "kilohertz"),
    "MHz": ("MHz", "megahertz"),
    "GHz": ("GHz", "gigahertz"),
    "V": ("V", "volt", "volts"),
    "mV": ("mV", "millivolt", "millivolts"),
    "kV": ("kV", "kilovolt", "kilovolts"),
    "W": ("W", "watt", "watts"),
    "kW": ("kW", "kilowatt", "kilowatts"),
    "MW": ("MW", "megawatt", "megawatts"),
    "A": ("A", "ampere", "amperes", "amp", "amps"),
    "mA": ("mA", "milliampere", "milliamperes"),
    "uA": ("uA", "\u00b5A", "\u03bcA", "microampere", "microamperes"),
    "J": ("J", "joule", "joules"),
    "kJ": ("kJ", "kilojoule", "kilojoules"),
    "MJ": ("MJ", "megajoule", "megajoules"),
    # Molecular biology
    "Da": ("Da", "dalton", "daltons"),
    "kDa": ("kDa", "kilodalton", "kilodaltons"),
    "bp": ("bp", "basepair", "basepairs"),
    "kb": ("kb", "kilobase", "kilobases", "kilobasepair", "kilobasepairs"),
    "Mb": ("Mb", "megabase", "megabases"),
    "Gb": ("Gb", "gigabase", "gigabases"),
    "nt": ("nt", "nucleotide", "nucleotides"),
    "rpm": ("rpm", "revolution", "revolutions"),
    # Energy / pressure / dose / radiation / length units a paper prints
    # (F019): a unit outside the table keyed its value as unitless, so a
    # `2500 kcal -> 2500 kJ` or `760 Torr -> 760 kPa` rewrite passed unseen.
    "kcal": ("kcal", "Kcal", "kilocalorie", "kilocalories"),
    "cal": ("cal", "calorie", "calories"),
    "Torr": ("Torr", "torr"),
    "mmHg": ("mmHg", "mmHG"),
    "bar": ("bar", "bars"),
    "atm": ("atm", "atmosphere", "atmospheres"),
    "psi": ("psi",),
    "IU": ("IU", "iu", "international unit", "international units"),
    "ppm": ("ppm",),
    "ppb": ("ppb",),
    "ppt": ("ppt",),
    "eq": ("eq", "equivalent", "equivalents"),
    "mEq": ("mEq", "meq"),
    "Osm": ("Osm", "osmol", "osmole", "osmoles"),
    "mOsm": ("mOsm", "mosm"),
    "dB": ("dB", "decibel", "decibels"),
    "Gy": ("Gy", "gray", "grays"),
    "mGy": ("mGy",),
    "Sv": ("Sv", "sievert", "sieverts"),
    "mSv": ("mSv",),
    "Bq": ("Bq", "becquerel", "becquerels"),
    "Ci": ("Ci", "curie", "curies"),
    "yd": ("yd", "yard", "yards"),
    "mi": ("mi", "mile", "miles"),
}
_FACT_SURVIVAL_UNIT_CANON = {
    alias: canonical
    for canonical, aliases in _FACT_SURVIVAL_UNIT_ALIASES.items()
    for alias in aliases
}
_FACT_SURVIVAL_COMPOUND_SIDE_RE = re.compile(
    r"^[A-Za-z\u00b5\u03bc][A-Za-z0-9\u00b5\u03bc]*$")
# Below this floor a value is a fact only when it carries a recognised unit or
# a fact LABEL (`pH 7`, `grade 2`, `score 9`). A bare lone digit stays un-keyed:
# a list marker, a section number or a cross-reference, and the documented
# R12-5b contract treats "3 blocks" as a count a rewrite may change. The
# unit/label line is `_fact_single_digit_is_fact`.
_FACT_SURVIVAL_MIN_DIGITS = 2
_FACT_SURVIVAL_SINGLE_DIGIT_LABEL_RE = re.compile(
    r"(?i)\b(?:ph|grade|score)\b[^.;\n]{0,24}$")


def _fact_survival_key(token) -> str:
    """One comparable key for a printed value or identifier."""
    raw = str(token or "").strip().rstrip(",.;:)")
    raw = raw.replace("\u2212", "-")          # Unicode minus is a sign (F093)
    if not raw:
        return ""
    if re.fullmatch(r"[+\-]?\d[\d,]*", raw):
        # A plain integer is EXACT: `repr(float(...))` merged distinct values
        # above 2^53 (123456789012345678 == 123456789012345679), so deleting
        # one while the other survived passed the fact gate. Keep the historic
        # `-55.0` spelling for values a float represents exactly.
        try:
            ival = int(raw.replace(",", ""))
            return repr(float(ival)) if abs(ival) <= 2 ** 53 else str(ival)
        except ValueError:
            pass
    if re.fullmatch(r"[+\-]?\d[\d,]*(?:\.\d+)?(?:[eE][+\-]?\d+)?", raw):
        # A signed value and a scientific-notation value are numeric facts:
        # normalise -55/+55 and 1.2e-4/1.2E-4 to one key (F093/F094).
        try:
            return repr(float(raw.replace(",", "")))
        except ValueError:
            pass
    if re.search(r"[A-Za-z/]", raw):
        return raw.lower()
    try:
        return repr(float(raw.replace(",", "")))
    except ValueError:
        return raw.replace(",", "")


def _fact_survival_canonical_unit(token) -> str:
    """The canonical spelling of a recognised unit token, or ""."""
    token = str(token or "")
    if token in _FACT_SURVIVAL_UNIT_CANON:
        return _FACT_SURVIVAL_UNIT_CANON[token]
    return token if token in _FACT_SURVIVAL_UNITS else ""


# Words that legitimately follow a one-letter UNIT ("5 V across the resistor",
# "20 W total", "50 A per channel"). Any other lowercase word after a single
# capital is a noun, so the letter is a group/grade label, not a unit (F084).
_FACT_SINGLE_LETTER_UNIT_FOLLOW = frozenset("""
across total per max min maximum minimum above below over under each every
daily weekly monthly annually respectively approximately about or and to in at
by for from with of on the a an is was were are has have than as that which
when while after before during versus vs
""".split())


def _fact_single_letter_is_label(follow: str) -> bool:
    """Is the lowercase word after a one-letter, count-following capital a noun?

    `55 A participants` reads the letter `A` as the ampere and then rejects the
    correct edit to `55 participants` as a changed measurement (F084). A real
    one-letter unit is followed by a unit reading (`across`, `total`, `per`) or
    by punctuation/end of phrase; a content noun means the letter was a label.
    """
    m = re.match(r"[ \t]+([A-Za-z][A-Za-z\-]*)", str(follow or ""))
    if not m:
        return False
    word = m.group(1)
    return word[0].islower() and word.lower() not in _FACT_SINGLE_LETTER_UNIT_FOLLOW


def _fact_survival_unit_after(text, end: int) -> str:
    """The recognised, canonicalised measurement unit after a value, or ""."""
    window = str(text or "")[int(end):int(end) + 24]
    m = _FACT_SURVIVAL_UNIT_RE.match(window)
    if not m:
        return ""
    unit = m.group("unit")
    if len(unit) == 1 and re.match(r"-[A-Za-z]", window[m.end():]):
        # The one-letter label of a hyphenated word ("12 A-rated") is not the
        # ampere (R01); a genuine unit is not glued to a following word.
        return ""
    if len(unit) == 1 and unit.isupper() and _fact_single_letter_is_label(
            window[m.end():]):
        # A single CAPITAL letter after a count is a group/grade LABEL far more
        # often than a unit: "55 A participants" was keyed as 55 amperes, so a
        # correct clarification to "55 participants" was rejected as a changed
        # measurement (F084). A real one-letter unit is followed by a unit
        # reading ("across", "total", "per"), not by a content noun.
        return ""
    canonical = _fact_survival_canonical_unit(unit)
    if canonical:
        return canonical
    # A compound unit ("mg/mL", "umol/L", "cells/mL") is one fact token: each
    # side must look like a unit word, and at least one side must be a
    # recognised unit so an ordinary "and/or" is not invented as a unit (R02).
    parts = unit.split("/")
    if len(parts) != 2 or not all(
            _FACT_SURVIVAL_COMPOUND_SIDE_RE.match(p) for p in parts):
        return ""
    sides = [_fact_survival_canonical_unit(p) for p in parts]
    if not any(sides):
        return ""
    if any(not side and len(part) == 1 for side, part in zip(sides, parts)):
        return ""
    return "/".join(side or part.lower() for side, part in zip(sides, parts))


def _fact_survival_value_key(raw, unit: str = "") -> str:
    """The comparable key of one numeric value, unit included when printed."""
    key = _fact_survival_key(raw)
    return f"{key} {unit}" if unit else key


def _fact_number_is_display_marker(text, match) -> bool:
    """A display/citation LABEL or bracketed number, never a fact.

    `Figure 12`, `Table 2`, `[1]` and `[^12]` number something else; their
    digits are not measurements, whatever their width.
    """
    text = str(text or "")
    before = text[:match.start()].rstrip().lower()
    if re.search(r"\b(?:fig(?:ure)?|tables?|sections?|eq(?:uation)?s?|"
                 r"ref(?:erence)?s?|appendix|step|line|panel)\s*$", before):
        return True
    return text[max(0, match.start() - 2):match.start()].endswith(("[", "^"))


def _fact_single_digit_is_marker(text, match) -> bool:
    """True for a one-digit match that is a marker rather than a fact.

    A lone `1`/`2` is a list marker, a section number or a cross-reference in
    nearly every paragraph, so it cannot prove a fact survived. The marker
    shapes are exempt; every other single digit is a value, count, score or
    grade (F010).
    """
    if _fact_number_is_display_marker(text, match):
        return True
    text = str(text or "")
    before = text[:match.start()].rstrip().lower()
    return bool(re.match(r"^[.)]\s", text[match.end():])
                and (not before or before.endswith(("\n", "."))))


def _fact_single_digit_is_fact(text, match) -> bool:
    """A one-digit value that carries a recognised unit or fact label (F010).

    `5 mg`, `pH 7`, `grade 2` and `score 9` are measurements/scores and must be
    keyed. A bare lone count (`3 blocks`) is NOT a survival token: R12-5b pins
    that contract, and a rewrite may legitimately change such a count.
    """
    if _fact_single_digit_is_marker(text, match):
        return False
    text = str(text or "")
    if _fact_survival_unit_after(text, match.end()):
        return True
    return bool(_FACT_SURVIVAL_SINGLE_DIGIT_LABEL_RE.search(text[:match.start()]))


def _fact_survival_tokens(text) -> list:
    """Numeric values and identifiers a text carries, in printing order."""
    found = []
    text = str(text or "")
    for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
        raw = match.group(0)
        if len(re.sub(r"\D", "", raw)) >= _FACT_SURVIVAL_MIN_DIGITS \
                or not _fact_single_digit_is_marker(text, match):
            found.append(raw)
    for match in _FACT_SURVIVAL_IDENT_RE.finditer(text):
        # The accession NUMBER, never the word "number" in front of it: the old
        # `accession[:\s]+[A-Z0-9]` captured "number" from "accession number
        # 12345" and lost the identifier itself (F08).
        found.append(match.group("accession") or match.group(0))
    return found


def _fact_survival_keys(units) -> set:
    keys = set()
    for unit in units or ():
        text = str(unit.get("text") or "")
        for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
            raw = match.group(0)
            if len(re.sub(r"\D", "", raw)) < _FACT_SURVIVAL_MIN_DIGITS \
                    and not _fact_single_digit_is_fact(text, match):
                continue
            keys.add(_fact_survival_value_key(
                raw, _fact_survival_unit_after(text, match.end())))
        for match in _FACT_SURVIVAL_IDENT_RE.finditer(text):
            keys.add(_fact_survival_key(match.group("accession") or match.group(0)))
    return keys


def _fact_survival_lost_tokens(text, surviving_keys, handoff_keys=()) -> list:
    """Values in `text` with no surviving carrier, unit included.

    A unit-bearing value survives only when the SAME value+unit key survives;
    a bare value recorded in the author hand-off (which names the number, not
    always its unit) still clears it, so the documented manual route is not
    broken.
    """
    lost = []
    text = str(text or "")
    handoff_keys = set(handoff_keys or ())
    for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
        raw = match.group(0)
        if len(re.sub(r"\D", "", raw)) < _FACT_SURVIVAL_MIN_DIGITS \
                and not _fact_single_digit_is_fact(text, match):
            continue
        unit = _fact_survival_unit_after(text, match.end())
        num_key = _fact_survival_key(raw)
        if unit:
            if _fact_survival_value_key(raw, unit) in surviving_keys:
                continue
            if num_key in handoff_keys:
                continue
            lost.append(f"{raw} {unit}")
        elif num_key not in surviving_keys and num_key not in handoff_keys:
            lost.append(raw)
    for match in _FACT_SURVIVAL_IDENT_RE.finditer(text):
        token = match.group("accession") or match.group(0)
        key = _fact_survival_key(token)
        if key not in surviving_keys and key not in handoff_keys:
            lost.append(token)
    return lost


def _fact_loss_examples(missing_units, surviving_keys, handoff_keys=()) -> list:
    """[(unit, [lost tokens])] for deleted units that took a fact with them."""
    lost = []
    for unit in missing_units or ():
        tokens = _fact_survival_lost_tokens(
            unit.get("text") or "", surviving_keys, handoff_keys)
        if tokens:
            lost.append((unit, tokens))
    return lost


def _fact_number_units(units) -> dict:
    """{bare number key: {unit, ...}} for the numeric values a text states."""
    out = {}
    for unit in units or ():
        text = str(unit.get("text") or "")
        for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
            raw = match.group(0)
            if len(re.sub(r"\D", "", raw)) < _FACT_SURVIVAL_MIN_DIGITS \
                    and not _fact_single_digit_is_fact(text, match):
                continue
            out.setdefault(_fact_survival_key(raw), set()).add(
                _fact_survival_unit_after(text, match.end()))
    return out


def _fact_text_skeleton(text) -> str:
    """The text with every value+unit replaced by its value marker.

    Two sentences with the same skeleton differ only in the measurement unit
    (or not at all): that is the signature of a pure unit edit, which may be a
    documented correction (`55 mg` -> `55 ml`, F04). A sentence that also
    changes any other word produces a different skeleton and stays reported.

    A unit-shaped token is stripped even when the table does not recognise it
    (`55 in` -> `55 cm`): the skeleton is the INPUT to the recorded-correction
    test, and an unknown base spelling must not make a pure unit fix look like a
    rewritten sentence. Recognition still decides whether a change is reported;
    it does not decide whether the documented correction route exists.
    """
    text = str(text or "")
    out, last = [], 0
    for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
        raw = match.group(0)
        if len(re.sub(r"\D", "", raw)) < _FACT_SURVIVAL_MIN_DIGITS:
            continue
        out.append(text[last:match.start()])
        out.append(f"<{_fact_survival_key(raw)}>")
        end = match.end()
        unit_match = _FACT_SURVIVAL_UNIT_RE.match(text[end:end + 24])
        if unit_match:
            token = unit_match.group("unit")
            if _fact_survival_unit_after(text, end) \
                    or re.fullmatch(r"[A-Za-z\u00b5\u03bc][A-Za-z0-9\u00b5\u03bc]*",
                                    token):
                end += unit_match.end()
        last = end
    out.append(text[last:])
    return _deleted_para_norm("".join(out)).lower()


def _measurement_named(raw, unit, text) -> bool:
    """Does `text` name this value+unit in any recognised spelling?"""
    forms = _FACT_SURVIVAL_UNIT_ALIASES.get(unit, (unit,))
    alt = "|".join(re.escape(f) for f in sorted(set(forms), key=len, reverse=True))
    return bool(re.search(
        rf"(?i)(?<![\w.]){re.escape(str(raw))}\s*(?:{alt})(?![\w])",
        str(text or "")))


def _unit_change_is_correction(base_text, cand_text, raw, base_unit, cand_units,
                               authority_text: str = "") -> bool:
    """Is this a RECORDED unit correction rather than a changed measurement?

    True only when (a) the two sentences are otherwise identical (their value
    skeletons match), (b) the candidate's replacement unit is a DIFFERENT unit,
    not a case variant (`m`/`M` are distinct measurements), and (c) the package's
    OWN author hand-off records the corrected measurement. Without (c) a pure
    unit edit is exactly the silent fact change this gate exists to catch (a
    real `55 millimeters` -> `55 milliliters` edit stays reported, F203); with
    it, the reviser has the documented way to repair a wrong base unit (F04).
    A rewrite that changes other words never qualifies.
    """
    if _fact_text_skeleton(base_text) != _fact_text_skeleton(cand_text):
        return False
    if "/" in str(base_unit):
        # A compound unit (`mg/kg`) states a RATE/ratio: changing one side is a
        # changed measurement, never a spelling correction (R02).
        return False
    for cand_unit in cand_units or ():
        if not cand_unit or cand_unit == base_unit:
            continue
        if "/" in cand_unit:
            continue
        if cand_unit.lower() == str(base_unit).lower():
            # A case-only change (m -> M) is a different unit, not a spelling.
            continue
        if authority_text and _measurement_named(raw, cand_unit, authority_text):
            return True
    return False


def _fact_unit_change_examples(base_units, cand_units, pairs=None,
                               authority_text: str = "") -> list:
    """[(unit, printed value, surviving units)] for a unit-only change.

    A sentence that survives fuzzy matching can still have had its measurement
    unit changed (`55 mg` -> `55 ml`). The deletion gate never saw that: the
    unit was not part of the key and the sentence was not "missing" (F07). A
    changed NUMBER is a correction, not this class, so only a value that
    survives with a DIFFERENT unit is reported.

    A pure unit edit on an otherwise identical sentence is the documented
    correction of a wrong unit and is NOT reported (F04); the caller's
    message no longer tells the reviser to restore the original.
    """
    if pairs is None:
        _m, _a, pairs = _match_content_unit_pairs(base_units, cand_units)
    cand_by_base = {id(base): cand for base, cand in pairs}
    changed = []
    for unit in base_units or ():
        text = str(unit.get("text") or "")
        paired = cand_by_base.get(id(unit))
        # Compare the MATCHED candidate occurrence, not the package-wide unit
        # set: a surviving copy of `55 mg` in another sentence must not hide a
        # `55 mg` -> `55 ml` change in this one (F129).
        surviving = _fact_number_units([paired]) if paired is not None else {}
        seen = set()
        # The base's own unit set for this number: a candidate that ADDS a
        # second unit ("55 mg or 55 ml") is a new fact even when the base unit
        # also survives.
        base_units_by_num = {}
        for _bm in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
            if len(re.sub(r"\D", "", _bm.group(0))) < _FACT_SURVIVAL_MIN_DIGITS \
                    and not _fact_single_digit_is_fact(text, _bm):
                continue
            base_units_by_num.setdefault(_fact_survival_key(_bm.group(0)), set()).add(
                _fact_survival_unit_after(text, _bm.end()))
        for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
            raw = match.group(0)
            if len(re.sub(r"\D", "", raw)) < _FACT_SURVIVAL_MIN_DIGITS \
                    and not _fact_single_digit_is_fact(text, match):
                continue
            printed_unit = _fact_survival_unit_after(text, match.end())
            num_key = _fact_survival_key(raw)
            if (num_key, printed_unit) in seen:
                continue
            seen.add((num_key, printed_unit))
            others = surviving.get(num_key)
            if not others:
                continue
            if printed_unit:
                if printed_unit in others:
                    added_units = (others - (base_units_by_num.get(num_key) or set())) - {""}
                    if not added_units:
                        continue
                    changed.append((unit, f"{raw} {printed_unit}",
                                    sorted(u or "(unitless)" for u in others)))
                    continue
                if _unit_change_is_correction(
                        text, paired.get("text") or "", raw, printed_unit,
                        others, authority_text):
                    continue
                changed.append((unit, f"{raw} {printed_unit}",
                                sorted(u or "(unitless)" for u in others)))
                continue
            # The base printed NO unit this table recognises, but the paired
            # candidate gives the same number a unit: the fact gained a
            # measurement. Unknown spellings are not invented as units above
            # ("55 of the animals"), yet a real `55 in` -> `55 cm` rewrite is a
            # changed measurement and must be reported (F019).
            gained = sorted(u for u in others if u)
            if not gained:
                continue
            if _unit_change_is_correction(
                    text, paired.get("text") or "", raw, "", others,
                    authority_text):
                continue
            changed.append((unit, f"{raw} (unitless)", gained))
    return changed


def _fact_unit_change_message(changed, label: str) -> str:
    def one(item):
        unit, printed, others = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} {printed!r} "
                f"survives only as {', '.join(others)}")

    return (f"{label}{len(changed)} measurement(s) keep the number but change its UNIT: "
            + "; ".join(one(x) for x in changed[:5])
            + (" ..." if len(changed) > 5 else "")
            + ". A unit is part of the fact: when the BASE unit was itself the defect, "
              "record the corrected measurement (value AND unit) in "
              "README-AUTHOR-TO-COMPLETE.md/MANUAL_STEPS.md with its evidence and make a "
              "unit-only edit -- a RECORDED pure unit fix is a correction and passes this "
              "gate; do not change a unit as a side effect of rewriting the sentence, and "
              "do not let a surviving sentence in another unit hide the change.")


# ---------------------------------------------------------------------
# IDENTITY INTEGRITY -- two spellings of one identity value in one package
# An identity field (an address, a name) is a fact, and a package cannot carry
# two spellings of it: one of them is a typo. The revise prompt already requires
# a wrong value to be corrected by writing the CORRECT fact, and a package that
# declares an identity statement authoritative supplies that fact; nothing made
# the rule mechanical, so a front-matter address that disagreed with the
# authoritative one could be reported as an "author query" and shipped twice.
# The check is deliberately narrow: it fires only when two occurrences share
# their local part and their DOMAINS differ by at most two characters, which is
# the signature of a domain typo and is not how two different people's
# addresses usually differ.
# ---------------------------------------------------------------------
_EMAIL_TOKEN_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _bounded_edit_distance(a: str, b: str, limit: int = 2) -> int:
    """Levenshtein distance, returning limit+1 as soon as it cannot beat limit."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i] + [0] * len(b)
        best = i
        for j, cb in enumerate(b, 1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1,
                             previous[j - 1] + (ca != cb))
            if current[j] < best:
                best = current[j]
        if best > limit:
            return limit + 1
        previous = current
    return previous[-1]


def fact_survival_required(insertions_allowed: bool, deletions_allowed: bool) -> bool:
    """Is the shared D8 fact-survival gate needed for this content-edit policy?

    It is needed exactly when a DELETION is permitted. The strict no-deletion
    mode already reports every missing base unit from `content_edit_problems`,
    while every mode that permits a deletion has no other gate that stops it
    from taking a value or identifier with it -- including `--disable-insertions`
    alone, where the unit-level deletion check does not run.
    """
    return bool(deletions_allowed)


def identity_typo_problems(candidate_package: Path, stage: str = "") -> list:
    """Two spellings of one address in the submitted prose.

    The package's own authoritative identity statement decides which spelling
    is correct; leaving both in place ships a typo the author cannot see. A pair
    that is genuinely two people (the heuristic cannot know) is disposed by
    recording both spellings in the package's own author hand-off, exactly like
    a removed fact: that record is what clears this gate.
    """
    package = Path(candidate_package)
    if not package.is_dir():
        return []
    handoff_texts = [text.lower() for _name, text in _manual_handoff_texts(package)]
    skipped: list = []
    seen = []
    for unit in _content_unit_sentences(package, skipped=skipped):
        for match in _EMAIL_TOKEN_RE.finditer(unit.get("text") or ""):
            address = match.group(0)
            local, _, domain = address.partition("@")
            seen.append((local, domain.lower(), address,
                         unit.get("document") or "", int(unit.get("line") or 0)))
    problems = []
    if skipped:
        # A corrupt/oversized submitted document makes this gate blind, not
        # clean: say so instead of reporting no typo pair (F196).
        names = ", ".join(sorted(set(skipped))[:6])
        problems.append(
            f"{stage + ': ' if stage else ''}{len(set(skipped))} submitted file(s) could "
            f"not be scanned for the identity-typo gate (corrupt, oversized, symlinked or "
            f"unreadable): {names}"
            + (" ..." if len(set(skipped)) > 6 else "")
            + ". The gate is UNENFORCED on those files; repair or remove them before "
              "retrying.")
    # Compare WHOLE addresses, not one local part's domains: the old key made a
    # same-domain local-part variant (`j.smith@` vs `jsmith@`) and a wider
    # domain typo invisible (F120). A near-identical local part on one domain,
    # a near-identical domain under one local part, and a one/two-character
    # edit of the full address are all two spellings of one identity.
    def _norm_addr_local(value: str) -> str:
        return re.sub(r"[._+-]", "", value.lower())

    def _norm_addr_domain(value: str) -> str:
        return re.sub(r"[._-]", "", value.lower().strip("."))

    def _one_identity(first, second) -> bool:
        local1, domain1, addr1 = first[0], first[1], first[2]
        local2, domain2, addr2 = second[0], second[1], second[2]
        if addr1.lower() == addr2.lower():
            return False
        nl1, nl2 = _norm_addr_local(local1), _norm_addr_local(local2)
        nd1, nd2 = _norm_addr_domain(domain1), _norm_addr_domain(domain2)
        if not nl1 or not nl2 or not nd1 or not nd2:
            return False
        if domain1 == domain2:
            # `j.smith@` and `jsmith@` (or a one-character local spelling).
            return (nl1 != nl2 and _bounded_edit_distance(nl1, nl2, 1) <= 1) \
                or (nl1 == nl2 and local1 != local2)
        if nl1 == nl2:
            if _bounded_edit_distance(domain1, domain2, 2) <= 2:
                return True
            # A wider typo (`uni.edu` vs `uni-edu.org`) is one spelling that
            # gained a label: compare the normalized whole addresses.
            full1, full2 = f"{nl1}@{nd1}", f"{nl2}@{nd2}"
            if full1.startswith(full2) or full2.startswith(full1):
                return abs(len(full1) - len(full2)) <= 6
        full1, full2 = f"{nl1}@{nd1}", f"{nl2}@{nd2}"
        return _bounded_edit_distance(full1, full2, 2) <= 2

    reported = set()
    for i in range(len(seen)):
        for j in range(i + 1, len(seen)):
            if not _one_identity(seen[i], seen[j]):
                continue
            first, second = seen[i], seen[j]
            key = tuple(sorted((first[2].lower(), second[2].lower())))
            if key in reported:
                continue
            if any(first[2].lower() in text and second[2].lower() in text
                   for text in handoff_texts):
                continue           # recorded for the author: a genuine pair
            reported.add(key)
            label = f"{stage}: " if stage else ""
            problems.append(
                f"{label}one address is printed two ways: "
                f"{first[2]} ({first[3]}:{first[4]}) and {second[2]} "
                f"({second[3]}:{second[4]}). One spelling is a typo, and the package's "
                f"own authoritative identity statement decides which: correct the other "
                f"occurrence to that value (an identity typo is a decidable correction, "
                f"not an author query). If the pair is genuinely two people, record both "
                f"spellings in README-AUTHOR-TO-COMPLETE.md or MANUAL_STEPS.md as "
                f"manual-required with the evidence -- that record clears this gate.")
    return problems[:3]


def _manual_handoff_texts(package: Path) -> list:
    """[(name, text)] of the package's OWN author hand-off files.

    The compliant route the prompts name is `README-AUTHOR-TO-COMPLETE.md` /
    `MANUAL_STEPS.md` beside the submitted documents. Reading them makes a
    gate's message actionable instead of sending the session into a retry loop
    no edit can pass. Only the package ROOT is read: a same-named file under
    `work/` (agent scratch) or an evidence area is not the author hand-off, so
    it must not be able to clear a gate. `read_text_bounded` keeps an
    agent-written file from exhausting memory and refuses a planted symlink.
    """
    root = Path(package)
    if not root.is_dir():
        return []
    wanted = {AUTHOR_TO_COMPLETE_README.lower(), "manual_steps.md"}
    out = []
    try:
        entries = sorted(root.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for path in entries:
        if path.name.lower() not in wanted or not path.is_file():
            continue
        text = read_text_bounded(path)
        if text:
            out.append((path.name, text))
    return out


_HANDOFF_TABLE_ID_RE = re.compile(r"(?i)\bT-\d+\b")


# Dates/timestamps in a hand-off line are metadata: their components are not
# the fact values the hand-off records (F121).
_HANDOFF_DATE_RE = re.compile(
    r"(?i)\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?Z?)?\b"
    r"|\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b")
_HANDOFF_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b")


def _manual_handoff_keys(package: Path) -> set:
    """Value keys the delivered package records in its author hand-off list.

    Only the row's ACTION column is read, never its id column: the standard
    table id `T-001` made `_fact_survival_tokens` produce the numeric key 1.0
    (T-002 -> 2.0), so every package with a hand-off table silently exempted
    the values 1, 2, ... from the fact gate (F195). A `T-###` occurrence
    anywhere on a line is dropped for the same reason.

    A DATE or timestamp is metadata, not a recorded fact value: `2026-11-01`
    used to emit the bare keys 1, 11 and 2026, so a line carrying only a date
    exempted a real `11 mg` loss without naming that fact (F121). The date and
    time spellings are removed before the token scan.
    """
    keys = set()
    for _name, text in _manual_handoff_texts(package):
        for line in str(text or "").splitlines():
            stripped = line.strip()
            if stripped.startswith("|"):
                cells = [c.strip() for c in stripped.strip("|").split("|")]
                if len(cells) > 1:
                    # The first column is the row id; the action/description
                    # columns are where a manual value is recorded.
                    line = " | ".join(cells[1:])
            line = _HANDOFF_TABLE_ID_RE.sub(" ", line)
            line = _HANDOFF_DATE_RE.sub(" ", line)
            line = _HANDOFF_TIME_RE.sub(" ", line)
            for token in _fact_survival_tokens(line):
                keys.add(_fact_survival_key(token))
    return keys


def _fact_pair_values(text):
    """[(bare numeric key, printed form)] and [identifier key] of one text."""
    nums, idents = [], []
    text = str(text or "")
    ident_spans = []
    for match in _FACT_SURVIVAL_IDENT_RE.finditer(text):
        token = match.group("accession") or match.group(0)
        idents.append((_fact_survival_key(token), token))
        ident_spans.append((match.start(), match.end()))
    for match in _FACT_SURVIVAL_NUMBER_RE.finditer(text):
        raw = match.group(0)
        ndig = len(re.sub(r"\D", "", raw))
        if ndig < 1:
            continue
        if any(a <= match.start() < b for a, b in ident_spans):
            # The `10.9999` prefix of a DOI is part of the identifier, not a
            # second fact: reporting it twice inflated the message (F004).
            continue
        if _fact_number_is_display_marker(text, match):
            # A display/citation LABEL number is not a fact, whatever its
            # width (`Figure 12`, `Table 2`), and neither is a bracketed
            # citation/list/footnote marker (`[1]`, `[^12]`).
            continue
        if ndig < _FACT_SURVIVAL_MIN_DIGITS and _fact_single_digit_is_marker(
                text, match):
            # A single digit can carry a real fact (`5 mg`, `pH 7`, a count),
            # and pair deltas need it so a 12 -> 6 correction is recognised as a
            # replacement rather than a deletion (R12-3). Exempt only a list
            # marker (`1.` at a line start) or a display label.
            continue
        unit = _fact_survival_unit_after(text, match.end())
        nums.append((_fact_survival_key(raw), f"{raw} {unit}".strip()))
    return nums, idents


def _fact_pair_delta_examples(pairs, handoff_keys=()) -> tuple:
    """(lost, added) values inside MATCHED pairs, corrections excluded.

    A value that disappears from a surviving sentence while a DIFFERENT value
    appears in the same sentence is a correction and stays allowed (R12-3). A
    value that disappears with no replacement is a lost fact (F003), and a value
    that appears with no removal is an insertion (F004). Identifiers follow the
    same rule.
    """
    handoff = set(handoff_keys or ())
    lost, added = [], []
    for base, cand in pairs or ():
        bnums, bids = _fact_pair_values(base.get("text"))
        cnums, cids = _fact_pair_values(cand.get("text"))
        for kind, bvals, cvals in (("num", bnums, cnums), ("ident", bids, cids)):
            bmap, cmap = {}, {}
            for key, printed in bvals:
                bmap.setdefault(key, printed)
            for key, printed in cvals:
                cmap.setdefault(key, printed)
            gone = [k for k in bmap if k not in cmap]
            new = [k for k in cmap if k not in bmap]
            pair_n = min(len(gone), len(new))
            for key in gone[pair_n:]:
                printed = bmap[key]
                if key not in handoff:
                    lost.append((base, [printed]))
            for key in new[pair_n:]:
                printed = cmap[key]
                if key not in handoff:
                    added.append((cand, [printed]))
    return lost, added


def _fact_pair_added_message(added, label: str) -> str:
    def one(item):
        unit, tokens = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} added "
                f"{', '.join(sorted(set(tokens)))} "
                f"({str(unit.get('text') or '')[:80]})")

    return (f"{label}{len(added)} surviving statement(s) gained a value or identifier that "
            f"the base did not state and did not replace: " + "; ".join(one(x) for x in added[:5])
            + (" ..." if len(added) > 5 else "")
            + ". A measurement, count or identifier is corrected in place (one value replaces "
              "another), never appended as a new fact. If the new fact is independently "
              "evidenced, record it in README-AUTHOR-TO-COMPLETE.md or MANUAL_STEPS.md with "
              "that evidence; otherwise remove it.")


def _fact_loss_message(lost, label: str) -> str:
    def one(item):
        unit, tokens = item
        return (f"{unit.get('document') or '?'}:{int(unit.get('line') or 0)} lost "
                f"{', '.join(sorted(set(tokens)))} "
                f"({str(unit.get('text') or '')[:80]})")

    return (f"{label}{len(lost)} deleted content unit(s) carry a value or identifier that no "
            f"surviving sentence states: " + "; ".join(one(x) for x in lost[:5])
            + (" ..." if len(lost) > 5 else "")
            + ". A wrong value, name, definition or claim is repaired by writing the CORRECT "
              "fact in place (rule D8); removing the sentence that carries it is not a repair. "
              "If the value cannot be decided from the package, record it in "
              "README-AUTHOR-TO-COMPLETE.md or MANUAL_STEPS.md as manual-required with the "
              "value to restore -- that record clears this gate; do not drop it silently.")


def _fact_exempt_sets(exempt_removed):
    """(text Counter, (document, text) Counter) of pipeline removals.

    Counters, not sets: one recorded removal exempts ONE base occurrence. A set
    exempted every identical copy, so deleting a second number-bearing copy took
    the last value with no fact-loss report (F005).
    """
    exempt_text, exempt_document = Counter(), Counter()
    for s in (exempt_removed or ()):
        if isinstance(s, (tuple, list)) and len(s) == 2:
            doc, sentence = s
            if str(sentence or "").strip():
                exempt_document[(str(doc), _deleted_para_norm(sentence).lower())] += 1
        elif str(s or "").strip():
            exempt_text[_deleted_para_norm(s).lower()] += 1
    return exempt_text, exempt_document


def fact_preservation_problems(base_package: Path, candidate_package: Path,
                               stage: str = "", exempt_removed=None) -> list:
    """Problems where a deleted base sentence took a value/identifier with it.

    `exempt_removed` honours the same exemptions the content-edit policy uses
    (the pipeline's own packaging removals), consumed one-to-one so one removal
    does not exempt every identical copy; a required removal then never trips
    this check.
    """
    base_package, candidate_package = Path(base_package), Path(candidate_package)
    if not base_package.is_dir() or not candidate_package.is_dir():
        return []
    exempt_text, exempt_document = _fact_exempt_sets(exempt_removed)
    skipped = []
    base_units = []
    for u in _content_unit_sentences(base_package, skipped=skipped):
        if _is_handoff_marker(u["text"]):
            # An author hand-off placeholder is not a fact-bearing sentence: in
            # `readme`/`off` its removal is REQUIRED, and treating that removal
            # as a lost fact made the documented placeholder rule unrepairable
            # (F194).
            continue
        doc_key = (u["document"], u["norm"])
        if exempt_text.get(u["norm"], 0) > 0:
            exempt_text[u["norm"]] -= 1
            continue
        if exempt_document.get(doc_key, 0) > 0:
            exempt_document[doc_key] -= 1
            continue
        base_units.append(u)
    cand_units = [u for u in _content_unit_sentences(candidate_package, skipped=skipped)
                  if not _is_handoff_marker(u["text"])]
    missing, _added = _match_content_units(base_units, cand_units)
    surviving = _fact_survival_keys(cand_units)
    handoff = _manual_handoff_keys(candidate_package)
    lost = _fact_loss_examples(missing, surviving, handoff)
    # A value can also vanish from a sentence that still MATCHES: the unit
    # change check below only sees a value that survives with a different unit,
    # never one that disappears entirely (F003). Check both directions of every
    # matched pair, treating a same-sentence removal+addition as a correction.
    missing_ids = {id(u) for u in missing}
    pairs = [(b, c) for b, c in _match_content_unit_pairs(base_units, cand_units)[2]
             if id(b) not in missing_ids]
    pair_lost, pair_added = _fact_pair_delta_examples(pairs, handoff)
    lost = lost + pair_lost
    # A unit-only change can live in a SURVIVING sentence (the fuzzy matcher
    # pairs "55 mg" with "55 ml"), so check matched units too. Units already in
    # `missing` are covered by the loss message; do not report them twice.
    # The package's own author hand-off is the documented channel for a value
    # the reviser must CHANGE rather than keep: a corrected unit recorded there
    # is a correction, not a silent fact change (F04).
    _authority = "\n".join(text for _name, text in _manual_handoff_texts(candidate_package))
    changed = _fact_unit_change_examples(
        [u for u in base_units if id(u) not in missing_ids], cand_units,
        authority_text=_authority)
    label = f"{stage}: " if stage else ""
    problems = []
    if skipped:
        # The gate matched only the files it could read. An unreadable submitted
        # document is an UNENFORCED pass, not a clean one: report it here too,
        # because `content_edit_problems` returns before its own scan in the
        # default (both-allowed) mode (F196).
        names = ", ".join(sorted(set(skipped))[:6])
        problems.append(
            f"{label}{len(set(skipped))} submitted file(s) could not be scanned for the "
            f"fact-survival gate (corrupt, oversized, symlinked or unreadable): {names}"
            + (" ..." if len(set(skipped)) > 6 else "")
            + ". The fact gate is UNENFORCED on those files; repair or remove them "
              "before retrying.")
    if lost:
        problems.append(_fact_loss_message(lost, label))
    if changed:
        problems.append(_fact_unit_change_message(changed, label))
    if pair_added:
        problems.append(_fact_pair_added_message(pair_added, label))
    return problems


def deletion_audit_problems(sb: Path, expected_rows: int = None,
                            expected_paragraphs=None, plan_ids=None,
                            expected_occurrences=None) -> list:
    """Problems with the revision audit's deleted-paragraph dispositions.

    `expected_rows` is the seed's row count: an audit that deletes rows instead
    of disposing them must not pass. A block without a disposition column is a
    problem too (the shared checker silently returns [] when the column is
    absent, which would turn a rewritten table into a clean audit). When
    `plan_ids` is given, a `fact removed — RP-xxx` disposition must name a row
    in the bounded-repair plan; otherwise the audit records a removal and asks
    for no repair. `expected_paragraphs` makes the row check identity-based:
    replacing a seed row with a different row while keeping the count must not
    pass either. `expected_occurrences` (the seed's rows) additionally binds
    every disposition to one stable occurrence id: two paragraphs that share
    their first 1,200 characters are distinct ids, so re-emitting one of them
    twice cannot cover both (PR151-007).
    """
    p = Path(sb) / "revision_audit" / "DELETED_PARAGRAPHS.md"
    if not p.is_file():
        return [f"{p.name} is missing: the deletion audit was not written"]

    # The SAME identity function the seed cell was written with: comparing the
    # seeded paragraph with a re-emitted row is a round-trip, and a different
    # normalisation on each side can only report a kept row as dropped (or a
    # dropped row as kept).
    _norm_para = _deletion_audit_identity
    problems, seen_rows = [], 0
    all_rows = []
    seen_paragraphs = set()
    seen_refs = {}
    expected_refs = [_deletion_audit_ref(i, row)
                     for i, row in enumerate(expected_occurrences or ())]
    check_plan = plan_ids is not None
    plan_ids = {str(x).strip().upper() for x in (plan_ids or ()) if str(x).strip()}
    _expected_paras = {_norm_para(x) for x in (expected_paragraphs or ())
                       if _norm_para(x)}
    _expected_ref_set = set(expected_refs)

    def _is_seeded_block(block) -> bool:
        """Is this block the seeded disposition table (not a session's summary)?

        The artifact's prompt says to edit the seeded table in place; it does
        not forbid an ADDITIONAL summary/coverage table, and sibling artifacts
        legitimately carry several tables. Only the block that reproduces the
        seeded occurrence ids/paragraphs (or the seeded header shape) is the
        contract-bearing table (F199). A summary table with a
        `disposition`-like column must not demand one verdict per metric row.
        """
        header = {str(h).strip().lower() for h in (block.get("header") or [])}
        # The seeded table's OWN header shape, not any table that happens to
        # call a column `#` and another `paragraph`: a session's appended
        # summary/coverage table was forced through per-row disposition checks.
        if ({"#", "document", "line", "paragraph"} <= header
                and any("disposition" in h for h in header)):
            # The exact-name lookup later reports a RENAMED column
            # (`disposition notes`) as "no disposition column" (F190); a
            # summary table without the seed's four identity columns is not
            # the contract-bearing block (F169).
            return True
        for row in block.get("rows") or ():
            ref = str(row.get("#") or "").strip()
            # A row only identifies the seed when the SEED's own identity set
            # exists and the row matches it; otherwise every table with a `#`
            # column would be treated as the disposition table.
            if ref and ref in _expected_ref_set:
                return True
            if _expected_paras and _norm_para(row.get("paragraph")) in _expected_paras:
                return True
        return False

    for block in parse_markdown_blocks(p):
        if not block["rows"]:
            continue
        if not _is_seeded_block(block):
            # A summary/coverage table the session appended: it is neither a
            # seeded row nor a disposition table, so it is out of this check.
            continue
        seen_rows += len(block["rows"])
        all_rows.extend(block["rows"])
        seen_paragraphs.update(_deletion_audit_identity(row.get("paragraph"))
                               for row in block["rows"]
                               if str(row.get("paragraph") or "").strip())
        for row in block["rows"]:
            ref = str(row.get("#") or "").strip()
            if ref:
                seen_refs[ref] = seen_refs.get(ref, 0) + 1
        # Resolve the disposition column ONCE, with the same exact-name
        # vocabulary `disposition_artifact_problems` accepts. The old substring
        # test (`"disposition" in header`) admitted `disposition notes`, while
        # the per-row lookup used the exact key `disposition` and found nothing:
        # every cell then read EMPTY and no problem was produced (F190).
        disp_key = next((k for k in DISPOSITION_COLUMNS if k in block["header"]), None)
        if disp_key is None:
            problems.append(f"{p.name} has a table with no disposition column; "
                            f"re-emit the seeded table with its last column intact")
            continue
        problems += disposition_artifact_problems(
            block["rows"], block.get("widths"), len(block["header"]))
        for row in block["rows"]:
            disposition = str(row.get(disp_key) or "").strip()
            if not disposition:
                # Already reported as an EMPTY cell by the shared checker.
                continue
            # The seed's `OK — nothing removed` row exists only when the seed
            # had no row: allow the phrase only there (F191).
            _empty_seed_row = (expected_rows == 0) or (
                expected_rows is None
                and str(row.get("#") or "").strip() in ("-", "\u2014"))
            if not _deletion_disposition_ok(
                    disposition, allow_nothing_removed=_empty_seed_row):
                problems.append(
                    f"{p.name} row {str(row.get('#') or '?').strip()} has a disposition "
                    f"outside the seeded vocabulary: {disposition[:80]!r}. Dispose it as "
                    f"`OK — <why no fact is lost>`, `manual-required`, or "
                    f"`fact removed — RP-xxx`")
        if check_plan:
            for row in block["rows"]:
                disposition = str(row.get(disp_key) or "")
                for match in re.finditer(r"(?i)fact\s+removed\s*[—–:-]\s*(RP-\d+)",
                                         disposition):
                    if match.group(1).upper() not in plan_ids:
                        problems.append(
                            f"{p.name} records {match.group(1)} as a removed fact but the "
                            f"bounded-repair plan has no row with that id")
    if expected_rows is not None and seen_rows < int(expected_rows):
        problems.append(f"{p.name} lists {seen_rows} row(s) but the seed listed "
                        f"{int(expected_rows)}: a deleted paragraph was removed from the "
                        f"audit instead of disposed")
    if expected_paragraphs is not None:
        missing = [_norm_para(p) for p in expected_paragraphs
                   if _norm_para(p) and _norm_para(p) not in seen_paragraphs]
        if missing:
            problems.append(f"{p.name} no longer carries {len(missing)} seeded paragraph "
                            f"row(s) (e.g. {missing[0][:90]!r}): a row was replaced or "
                            f"dropped instead of disposed")
    if expected_refs:
        missing_refs = [r for r in expected_refs if not seen_refs.get(r)]
        duplicated = [r for r in expected_refs if seen_refs.get(r, 0) > 1]
        if missing_refs:
            problems.append(
                f"{p.name} no longer carries {len(missing_refs)} seeded row id(s) "
                f"(e.g. {missing_refs[0]!r}): every seeded occurrence needs its own "
                f"disposed row; a duplicate of another row does not cover it")
        if duplicated:
            problems.append(
                f"{p.name} disposes seeded row id(s) {len(duplicated)} time(s) instead of "
                f"once (e.g. {duplicated[0]!r}): one paragraph cannot be disposed twice "
                f"in place of a distinct one")
    # The dispositions are the audit's own record of what a deletion cost. A row
    # disposed `OK — no fact is lost` while the value it carried appears nowhere
    # in the delivered package is a false record (D8), whatever the revise stage
    # was told. Check the FULL seeded paragraph, not the table's truncated cell.
    _full_by_ref = {_deletion_audit_ref(i, row): str(row.get("paragraph") or "")
                    for i, row in enumerate(expected_occurrences or ())}
    problems += [f"{p.name}: {item}"
                 for item in deletion_row_fact_loss_problems(sb, all_rows, _full_by_ref)]
    return problems


def _markdown_outside_fences(text: str) -> str:
    """`text` with fenced code blocks removed.

    A response letter may show a code sample; a `## <id>` heading or a
    `**Comment:**` line inside it is an EXAMPLE, not a response section or a
    reviewer quotation. Splitting the raw letter counted both. Fences are the
    Markdown triple-backtick/tilde form; the closing fence must use the same
    character and be at least as long as the opening.
    """
    # HTML comments are invisible to a Markdown renderer: a letter that is
    # entirely an HTML comment used to satisfy the heading/Comment checks.
    text = re.sub(r"<!--.*?-->", "", str(text or ""), flags=re.S)
    out, fence = [], None
    for line in text.splitlines():
        m = re.match(r"[ \t]*(`{3,}|~{3,})", line)
        if fence is None:
            if m:
                fence = m.group(1)
                continue
            out.append(line)
        else:
            # Only a bare closing fence closes: a fence-like line with trailing
            # text is CONTENT, not the end of the block.
            close = re.fullmatch(r"[ \t]*(`{3,}|~{3,})[ \t]*", line)
            if (close and close.group(1)[0] == fence[0]
                    and len(close.group(1)) >= len(fence)):
                fence = None
    return "\n".join(out)


def response_comment_quotes(letter: str) -> dict:
    """{concern id: the verbatim `**Comment:**` quotation in that block}.

    The response letter is agent-written prose; one `## <id>` block per concern
    carries a `**Comment:** "..."` line (the prompt's shape). A block with no
    Comment line has no entry, so the postcheck can demand one (F60). Fenced
    examples are not blocks: a code sample must not satisfy the gate.
    """
    out = {}
    for part in re.split(r"(?m)^##\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        comments = re.findall(r"(?m)^\s*\*\*Comment:\*\*\s*(.+)$", part)
        if len(comments) != 1:
            # Two Comment lines: the parser used to keep the first and never
            # check the second, so an invented reviewer quotation could ship.
            # Treat the block as having no valid Comment; the postcheck fails it.
            continue
        quote = comments[0].strip().strip("\"'“”‘’").strip()
        if quote:
            out[m.group(1)] = quote
    return out


def response_answers(letter: str) -> dict:
    """{concern id: the non-empty `**Response:**` answer in that block}.

    The response prompt's block has three parts: the `## <id>` heading, the
    reviewer's `**Comment:**` quotation and the authors' `**Response:**` answer.
    Only the first two were parsed, so a certified letter could carry a quote
    and a Changes line and answer nothing at all (F099). Fenced examples are not
    blocks; a block with two answers is ambiguous and therefore has none (the
    postcheck fails it). An answer may follow the marker on the next non-empty
    line, but never from another `**Field:**` line.
    """
    out = {}
    for part in re.split(r"(?m)^##\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        answers, lines = [], part.splitlines()
        for idx, line in enumerate(lines):
            am = re.match(r"\s*\*\*Response:\*\*\s*(.*)$", line)
            if not am:
                continue
            text = am.group(1).strip()
            if not text:
                for nxt in lines[idx + 1:]:
                    nxt = nxt.strip()
                    if not nxt:
                        continue
                    if re.match(r"\*\*[^*]+\*\*\s*:?", nxt):
                        break
                    text = nxt
                    break
            if text:
                answers.append(text)
        if len(answers) == 1:
            out[m.group(1)] = answers[0]
    return out


def response_letter_change_paths(letter: str) -> dict:
    """{concern id: [file paths cited by its `**Changes:**` lines]}.

    The letter and `response_map.json` are independent outputs: the postcheck
    validates the map's paths, so a letter could claim a change the map never
    records and still pass. This parser supplies the LEFT side of the binding;
    the postcheck requires every path the letter cites to be one the same
    concern's validated map row carries (PR151-033). The parser is deliberately
    conservative: an unparseable Changes line is left to the human review rather
    than failed on a path guess, and fenced examples are not blocks.
    """
    out = {}
    for part in re.split(r"(?m)^##\s+", _markdown_outside_fences(letter))[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        paths = []
        for line in re.findall(r"(?m)^\s*\*\*Changes:\*\*\s*(.+)$", part):
            payload = line.strip().strip("<>").strip()
            pm = re.match(r"([^:\s]+):", payload)
            if pm:
                candidate = pm.group(1).strip("<>`'\"")
            else:
                candidate = payload.split()[0].strip("<>`'\"") if payload.split() else ""
            if candidate and ("/" in candidate or "." in candidate) \
                    and not candidate.startswith(("http:", "https:")):
                paths.append(candidate)
        if paths:
            out[m.group(1)] = paths
    return out


def response_comment_is_verbatim(comment: str, concern_quote: str) -> bool:
    """Is `comment` a contiguous, whitespace-normalised excerpt of the verified quote?

    The letter promises a VERBATIM quotation. Containment in EITHER direction
    accepted a quote with invented reviewer words appended (the true quote stayed
    a substring); only the comment being contained in the already-verified
    concern quote proves every word came from the reviewer. A shorter excerpt is
    still allowed, but the match is CASE-SENSITIVE and must fall on word
    boundaries: `US` is not `us`, and `valid` is not a quotation of `invalid`.
    """
    c_norm = " ".join(str(comment or "").split())
    q_norm = " ".join(str(concern_quote or "").split())
    if not c_norm:
        return False
    pos = q_norm.find(c_norm)
    while pos >= 0:
        before = q_norm[pos - 1] if pos else ""
        end = pos + len(c_norm)
        after = q_norm[end] if end < len(q_norm) else ""
        if not (before.isalnum() or before == "_") \
                and not (after.isalnum() or after == "_"):
            return True
        pos = q_norm.find(c_norm, pos + 1)
    return False


def response_heading_occurrences(pid: str, blob: str) -> int:
    """How many markdown headings name `pid` (one response block per concern).

    `_finding_id_occurrences` counted every mention, so a legitimate
    cross-reference in another block ("we also address R1-2") made the referenced
    concern look duplicated and failed its block. The prompt's contract is one
    HEADING per concern, so only headings are counted here. The heading's id is
    parsed as a COMPLETE token: `R1-1-extra` is a different concern, not a
    second `R1-1` block, and fenced examples are not headings.
    """
    count = 0
    for m in re.finditer(r"(?m)^\s{0,3}#{1,6}\s*([A-Za-z0-9_.\-]+)",
                         _markdown_outside_fences(blob)):
        if m.group(1) == str(pid):
            count += 1
    return count


def response_local_problems(sb: Path, target: Path = None) -> list:
    """The ctx-free half of `postcheck_response`, shared with the pre-flight.

    These are the detectors that need only the sandbox: the letter's per-concern
    `## <id>` block, the `**Comment:**` presence, the map's status/response
    contract, and the letter's `**Changes:**` binding to map entries whose files
    exist in the package. The postcheck adds the concern ledger's verbatim quote,
    the already-addressed rule and the before/after span check, which need the
    concern run's state (F184).
    """
    errs = []
    md = sb / JOURNAL_RESPONSE_MD_REL
    letter = ""
    if not md.is_file():
        errs.append(f"{JOURNAL_RESPONSE_MD_REL} is missing: the response to reviewers is "
                    f"the deliverable of this mode")
    else:
        letter = read_text_bounded(md)
        if letter is None:
            errs.append(f"{JOURNAL_RESPONSE_MD_REL} could not be read (it is a symlink/"
                        f"non-regular file or over the byte budget)")
            letter = ""
        elif not letter.strip():
            errs.append(f"{JOURNAL_RESPONSE_MD_REL} is EMPTY: the response to reviewers "
                        f"must carry one block per concern")
    data = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
    if not isinstance(data, dict):
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} is missing/unparsable (the letter's "
                    f"machine-readable map)")
        return errs
    rows = [x for x in (data.get("rows") or []) if isinstance(x, dict)]
    target = Path(target) if target is not None else sb / "target"
    try:
        _decl = declared_submission_set(target)
        declared = set(_decl.get("files") or ()) if _decl.get("declared") else set()
    except Exception:                                                # noqa: BLE001
        declared = set()
    comment_quotes = response_comment_quotes(letter)
    answers = response_answers(letter)
    letter_changes = response_letter_change_paths(letter)
    for row in rows:
        cid = str(row.get("id") or "")
        status = str(row.get("status") or "").strip()
        response = str(row.get("response") or "").strip()
        if status not in ("addressed", "partially-addressed", "already-addressed", "planned",
                          "not-applicable"):
            errs.append(f"response row {cid!r}: status {status!r} is not one of addressed/"
                        f"partially-addressed/already-addressed/planned/not-applicable")
        if not response:
            errs.append(f"response row {cid!r}: the response sentence is empty")
        if cid and letter.strip():
            mentions = response_heading_occurrences(cid, letter)
            if not mentions:
                errs.append(f"response letter does not carry a `## {cid}` block")
            elif mentions > 1:
                errs.append(f"response letter carries {mentions} `## {cid}` headings: "
                            f"exactly one block per concern is required")
        if cid and letter.strip() and not comment_quotes.get(cid):
            errs.append(f"response {cid!r}: no **Comment:** line carries the reviewer's "
                        f"verbatim quotation")
        if cid and letter.strip() and not answers.get(cid):
            errs.append(f"response {cid!r}: the block carries no non-empty **Response:** "
                        f"line answering the concern; every block must say what the authors "
                        f"did, or why they did not")
        changes = [c for c in (row.get("changes") or []) if isinstance(c, dict)]
        new_data = [str(x) for x in (row.get("new_data") or []) if str(x).strip()]
        map_paths = {str(c.get("file") or "").strip() for c in changes
                     if str(c.get("file") or "").strip()} | set(new_data)
        for lp in letter_changes.get(cid) or []:
            if lp not in map_paths:
                errs.append(
                    f"response {cid!r}: the letter's `**Changes:**` line cites {lp!r}, "
                    f"but {JOURNAL_RESPONSE_MAP_REL} records no change or new-data file "
                    f"with that path for this concern")
        if status in ("planned", "not-applicable", "already-addressed") \
                and (changes or new_data):
            errs.append(f"response row {cid!r}: status {status!r} must not list completed "
                        f"changes/new data")
        for c in changes:
            f = str(c.get("file") or "").strip()
            operation = str(c.get("operation") or "edit").strip().lower()
            if operation not in ("edit", "remove"):
                errs.append(f"response row {cid!r}: change operation {operation!r} is not "
                            f"`edit` or `remove`")
            if not f:
                errs.append(f"response row {cid!r}: a change entry names no file")
            elif Path(f).is_absolute() or ".." in Path(f).parts:
                errs.append(f"response row {cid!r}: change file {f!r} is not a "
                            f"package-relative path")
            elif operation == "remove":
                if (target / f).is_file():
                    errs.append(f"response row {cid!r}: change {f!r} is recorded as "
                                f"`remove`, but the package still carries it")
            elif not (target / f).is_file():
                errs.append(f"response row {cid!r}: change file {f!r} does not exist in the "
                            f"package -- the letter must not cite a file the revision does not "
                            f"carry")
            elif declared and f not in declared:
                errs.append(f"response row {cid!r}: change file {f!r} is not in the package's "
                            f"DECLARED submitted set")
        for f in new_data:
            if Path(f).is_absolute() or ".." in Path(f).parts:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not a "
                            f"package-relative path")
            elif not (target / f).is_file():
                errs.append(f"response row {cid!r}: new-data file {f!r} does not exist in "
                            f"the package")
            elif declared and f not in declared:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not in the "
                            f"package's DECLARED submitted set")
    return errs


def postcheck_response(ctx: Ctx, rec: dict):
    """Modes 2-4: the letter covers every concern and cites the package truthfully."""
    sb = ctx.sandbox_of(rec)
    r = int(rec.get("round") or 1)
    errs, warns = [], []
    # The letter session receives the reviewer-visible manuscript beside the
    # letter; like every other journal stage it must not edit, drop or add it.
    errs.extend(original_submission_staging_problems(ctx, sb))
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "response", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    target = sb / "target"
    try:
        src = _journal_concern_source(ctx, r)
    except RuntimeError:
        src = None
        errs.append("the concern ledger's sandbox is missing (no concerns/feedback/repair run "
                    "in this round): the letter cannot be verified against the concerns")
    ledger_rows = {str(row.get("id")): row
                   for row in (journal_concern_rows(src) if src else [])}
    md = sb / JOURNAL_RESPONSE_MD_REL
    letter = ""
    if not md.is_file():
        errs.append(f"{JOURNAL_RESPONSE_MD_REL} is missing: the response to reviewers is the "
                    f"deliverable of this mode")
    else:
        letter = read_text_bounded(md)
        if letter is None:
            errs.append(f"{JOURNAL_RESPONSE_MD_REL} could not be read (it is a symlink/"
                        f"non-regular file or over the byte budget): the response to "
                        f"reviewers must be a readable text deliverable")
            letter = ""
        elif not letter.strip():
            # A 0-byte file is present but not a letter: without this check the
            # per-concern mention test was skipped (`if cid and letter`), so a
            # mode whose deliverable IS the letter could be certified empty.
            errs.append(f"{JOURNAL_RESPONSE_MD_REL} is EMPTY: the response to "
                        f"reviewers must carry one block per concern")
    comment_quotes = response_comment_quotes(letter)
    answers = response_answers(letter)
    letter_changes = response_letter_change_paths(letter)
    data = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
    if not isinstance(data, dict):
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} is missing/unparsable (the letter's "
                    f"machine-readable map)")
        errs.extend(input_mismatches(ctx, rec))
        return (not errs), errs, warns, None
    rows = [x for x in (data.get("rows") or []) if isinstance(x, dict)]
    got = [str(x.get("id") or "") for x in rows]
    want = list(ledger_rows)
    if sorted(got) != sorted(want):
        missing = sorted(set(want) - set(got))
        extra = sorted(set(got) - set(want))
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} covers {len(got)} concern(s), the ledger has "
                    f"{len(want)}"
                    + (f"; missing: {', '.join(missing[:5])}" if missing else "")
                    + (f"; extra: {', '.join(extra[:5])}" if extra else ""))
    for row in rows:
        cid = str(row.get("id") or "")
        status = str(row.get("status") or "").strip()
        response = str(row.get("response") or "").strip()
        if status not in ("addressed", "partially-addressed", "already-addressed", "planned",
                          "not-applicable"):
            errs.append(f"response row {cid!r}: status {status!r} is not one of addressed/"
                        f"partially-addressed/already-addressed/planned/not-applicable")
        if not response:
            errs.append(f"response row {cid!r}: the response sentence is empty")
        # The prompt requires a VERBATIM `**Comment:** "<reviewer quote>"`
        # block per concern. Nothing used to check it, so an invented or
        # paraphrased quote passed (F60). The concern ledger's own `quote` was
        # itself verified against the feedback when the ledger was written, so
        # it is the authority here.
        if letter.strip() and not answers.get(cid):
            # The letter prompt makes `**Response:**` one of the block's three
            # parts; parsing only the Comment left the answer unchecked, so a
            # certified letter could answer nothing (F099).
            errs.append(f"response {cid!r}: the block carries no non-empty **Response:** "
                        f"line answering the concern; every block must say what the authors "
                        f"did, or why they did not")
        concern_quote = " ".join(str((ledger_rows.get(cid) or {}).get("quote") or "").split())
        comment = comment_quotes.get(cid)
        if concern_quote and not comment:
            errs.append(f"response {cid!r}: no **Comment:** line carries the reviewer's "
                        f"verbatim quotation")
        elif concern_quote and comment:
            c_norm = " ".join(comment.split()).lower()
            # A four-word floor is guidance for an EXCERPT. The complete verified
            # quote may itself be shorter ("Fix units."), and it cannot be
            # expanded without inventing reviewer words.
            _full_quote = (" ".join(concern_quote.split()).lower() == c_norm)
            if len(re.findall(r"\S+", c_norm)) < 4 and not _full_quote:
                errs.append(f"response {cid!r}: the Comment quotation is shorter than 4 words "
                            f"({comment!r}); quote the reviewer's own wording, not a label")
            elif not response_comment_verifies(ctx, sb, ledger_rows.get(cid), comment,
                                                concern_quote):
                errs.append(f"response {cid!r}: the Comment quotation is not verbatim from the "
                            f"reviewer feedback (preserve its typos and punctuation; it may be "
                            f"a shorter excerpt but must add no words)")
        changes = [c for c in (row.get("changes") or []) if isinstance(c, dict)]
        new_data = [str(x) for x in (row.get("new_data") or []) if str(x).strip()]
        # Bind the letter's own `**Changes:**` claims to the same row's validated
        # map entries. One direction only: every path the letter cites must be a
        # path this row records. (A map entry the letter omits is a wording
        # omission, not a false claim, and the response text may legitimately
        # summarize several entries in one line.)
        _letter_paths = letter_changes.get(cid) or []
        _map_paths = {str(c.get("file") or "").strip() for c in changes
                      if str(c.get("file") or "").strip()} | set(new_data)
        for _lp in _letter_paths:
            if _lp not in _map_paths:
                errs.append(
                    f"response {cid!r}: the letter's `**Changes:**` line cites {_lp!r}, "
                    f"but {JOURNAL_RESPONSE_MAP_REL} records no change or new-data file "
                    f"with that path for this concern (the letter may not claim a change "
                    f"the machine-readable map does not carry)")
        if status == "planned" and _letter_paths:
            errs.append(
                f"response {cid!r}: the letter lists completed `**Changes:**` although the "
                f"row status is 'planned' (a planned answer claims nothing done yet)")
        # The package may DECLARE a narrower submitted set in its own README.
        # Response checking used to validate only existence in target/, so a
        # cited file that publication later strips passed the letter gate and
        # shipped as a dangling reference (rule 9).
        _decl = declared_submission_set(target)
        _declared = set(_decl.get("files") or ()) if _decl.get("declared") else set()
        for c in changes:
            f = str(c.get("file") or "").strip()
            operation = str(c.get("operation") or "edit").strip().lower()
            if operation not in ("edit", "remove"):
                errs.append(f"response row {cid!r}: change operation {operation!r} is not "
                            f"`edit` or `remove`")
                operation = "edit"
            if not f:
                errs.append(f"response row {cid!r}: a change entry names no file")
            elif not submit_code_of(ctx) and is_code_rel(f):
                errs.append(f"response row {cid!r}: change file {f!r} points into {CODE_DIR}/, "
                            f"which is never submitted (the analysis code is not part of the "
                            f"submission): cite a submission document, or describe the code "
                            f"change in the response text instead")
            elif (is_evidence_rel(f) or _is_aux_doc(Path(f).name)
                  or is_bookkeeping_name(Path(f).name)
                  or "work" in Path(f).parts[:-1]):
                errs.append(f"response row {cid!r}: change file {f!r} is not a submission "
                            f"document (bookkeeping/auxiliary/evidence files never ship)")
            elif is_non_submitted_readme_name(Path(f).name):
                errs.append(f"response row {cid!r}: change file {f!r} is a README*.md/"
                            f"README*.txt file, which is never submitted (the author's own "
                            f"documentation): cite a submission document, or describe the change "
                            f"in the response text instead")
            elif Path(f).is_absolute() or ".." in Path(f).parts:
                errs.append(f"response row {cid!r}: change file {f!r} is not a package-relative "
                            f"path (absolute and parent-relative paths can leave the package)")
            elif operation == "remove":
                # A justified whole-file deletion: the file is GONE from target/
                # by design, so the existence rule must not demand it there.
                # The removal is verified against the pre-revision package when
                # one is staged, and the file must not still be shipped.
                if (target / f).is_file():
                    errs.append(f"response row {cid!r}: change {f!r} is recorded as "
                                f"`remove`, but the package still carries it")
                else:
                    preimages = _response_preimage_dirs(ctx, rec, sb)
                    if preimages and not any((d / f).is_file() for d in preimages):
                        errs.append(f"response row {cid!r}: change {f!r} is recorded as "
                                    f"`remove`, but no pre-revision package staged here "
                                    f"carries that file (name the file the revision removed)")
            elif not (target / f).is_file():
                # `exists()` is also true for a DIRECTORY: `figures/` passed the
                # change-path gate with no document behind the claim. The prompt
                # requires every path to name a file.
                errs.append(f"response row {cid!r}: change file {f!r} does not exist in the "
                            f"package -- the letter must not cite a file the revision does not "
                            f"carry")
            elif _declared and f not in _declared:
                errs.append(f"response row {cid!r}: change file {f!r} is not in the package's "
                            f"DECLARED submitted set, so the assembled submission will not "
                            f"carry the file the letter cites")
        for f in new_data:
            if not submit_code_of(ctx) and is_code_rel(f):
                errs.append(f"response row {cid!r}: new-data file {f!r} points into {CODE_DIR}/, "
                            f"which is never submitted (the analysis code is not part of the "
                            f"submission): cite a submission document, or describe the code "
                            f"change in the response text instead")
            elif is_evidence_rel(f) or is_bookkeeping_name(Path(f).name) \
                    or "work" in Path(f).parts[:-1]:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not a submission "
                            f"document (bookkeeping/evidence files never ship)")
            elif is_non_submitted_readme_name(Path(f).name):
                errs.append(f"response row {cid!r}: new-data file {f!r} is a README*.md/"
                            f"README*.txt file, which is never submitted (the author's own "
                            f"documentation): cite a submission document, or describe the change "
                            f"in the response text instead")
            elif Path(f).is_absolute() or ".." in Path(f).parts:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not a "
                            f"package-relative path (absolute and parent-relative paths can "
                            f"leave the package)")
            elif not (target / f).is_file():
                errs.append(f"response row {cid!r}: new-data file {f!r} does not exist in the "
                            f"package")
            elif _declared and f not in _declared:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not in the package's "
                            f"DECLARED submitted set, so the assembled submission will not "
                            f"carry the file the letter cites")
        src_row = ledger_rows.get(cid) or {}
        if status == "already-addressed" \
                and str(src_row.get("disposition") or "") != "already-addressed":
            errs.append(f"response row {cid!r}: status 'already-addressed' is only valid when the "
                        f"concern ledger marks this concern already-addressed (it says "
                        f"{str(src_row.get('disposition') or 'nothing')!r})")
        if status in ("addressed", "partially-addressed") and not changes and not new_data:
            errs.append(f"response row {cid!r}: status {status!r} claims work done but cites no "
                        f"change and no new data file")
        if status in ("planned", "not-applicable", "already-addressed") \
                and (changes or new_data):
            errs.append(f"response row {cid!r}: status {status!r} must not list completed "
                        f"changes/new data")
        if status in ("addressed", "partially-addressed") \
                and str(src_row.get("action") or "") == "new-experiment" and not new_data:
            errs.append(f"response row {cid!r}: the concern needs a new experiment; an "
                        f"'addressed' answer must cite the new data file(s)")
        if cid and letter.strip():
            mentions = response_heading_occurrences(str(cid), letter)
            if not mentions:
                errs.append(f"response letter does not carry a `## {cid}` block")
            elif mentions > 1:
                # One HEADING per concern; a cross-reference elsewhere in the
                # letter is prose, not a second block.
                errs.append(f"response letter carries {mentions} `## {cid}` headings: "
                            f"exactly one block per concern is required")
    errs.extend(_response_change_span_problems(sb, target, rows))
    # Like every sibling postcheck: the response session must not rewrite the
    # read-only package copy its letter is verified against (target/), or the
    # change citations can "exist" in a package that was never checked.
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# Ledger dispositions that record an ACTUAL edit. `false-positive`,
# `manual-required`, `not-found-in-source`, `clarification`, `discarded` and
# `dropped-by-audit` are non-actions: their rows authorize no file change in a
# concern-scoped revision (F15).
_SCOPED_ACTIONABLE_VERDICTS = frozenset({
    "confirmed", "fixed", "fixed-with-caveat", "placeholder-inserted"})


def _scope_tree_files(root: Path, unreadable: list = None) -> dict:
    """{exact relative path: (rel, sha256)} of a package's submission files.

    The key is the EXACT path, not `_doc_key`: two distinct documents that
    differ by a trailing single letter (`appendix-a.docx` / `appendix-b.docx`)
    both reduce to `appendix.docx`, and the old dict let the second overwrite
    the first in `want`/`got` -- the guard then missed a dropped sibling and
    compared one document's digest against another's. A version-token rename is
    paired later, only when the stripped key is unambiguous on both sides.

    A path that cannot be hashed is NOT silently dropped (F101): dropping it
    from BOTH trees made "could not read this file" indistinguishable from "this
    file did not change", which hid a wholesale rewrite behind `chmod 000`. The
    caller passes `unreadable` to receive those paths and reports them.
    """
    out = {}
    if not root.is_dir():
        return out
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith("~$") or _is_aux_doc(p.name):
            continue
        rel = p.relative_to(root).as_posix()
        if is_evidence_rel(rel):
            continue
        if "work" in rel.split("/")[:-1] or is_bookkeeping_name(p.name):
            continue
        try:
            out[rel] = (rel, sha256_file(p))
        except OSError:
            if unreadable is not None:
                unreadable.append(rel)
            continue
    return out


def _collapse_ws(text: str) -> str:
    """Whitespace-insensitive form of a document (for the exemption comparison).

    Removing a mid-line sentence also removes the whitespace that separated it
    from its neighbour, so the re-stripped base and the revised file can differ
    only in whitespace. That difference is not a content edit.
    """
    return " ".join((text or "").split())

def _pipeline_change_is_explained(base: Path, rev: Path, rel: str,
                                  removed=()) -> bool:
    """Is `rev/rel` exactly `base/rel` with the RECORDED removals applied?

    `pipeline_changed` exempts the orchestrator's own PKG-2 sentence removal.
    Exempting the WHOLE file let a concern-scoped session also change an
    unrelated value in it (F179). Bounding it to "the revised text is a
    subsequence of the base" still exempted any additional deletion, so an
    unrelated sentence could be removed without a ledger row. The exemption is
    now the recorded removed sentences THEMSELVES, keyed to the document they
    were removed from (`removed` is [(document, sentence), ...]): only the
    pipeline's own spans are neutralized, and every remaining difference still
    needs a structured ledger row.
    """
    try:
        b = read_text_bounded(base / rel)
        r = read_text_bounded(rev / rel)
    except OSError:
        return False
    if b is None or r is None:
        return False
    if b == r:
        return True
    for item in (removed or ()):
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            continue
        document, sentence = str(item[0] or ""), str(item[1] or "").strip()
        if document != rel or not sentence:
            continue
        if sentence in b:
            b = b.replace(sentence, "", 1)
    return _collapse_ws(b) == _collapse_ws(r)
def scoped_scope_problems(ctx: Ctx, sb: Path, rev: Path, pipeline_changed=(),
                          removed=()) -> list:
    """The major/minor scope guard: only concern-driven edits are allowed.

    File-level and mechanical: an added or deleted file is an error; a modified
    file must be named in the package's revision ledger (which `postcheck_revise`
    requires to name every frozen finding id). The prompt asks for hunk-level
    discipline; this is the enforceable floor.

    `pipeline_changed` names the files the ORCHESTRATOR's own repairs touched
    before this check ran (the PKG-2 removal of a dangling reference, which is a
    submission-surface rule and not a concern-driven edit): those are exempt --
    the session never made them and cannot name them in its ledger -- and the
    exemption is reported by the caller. `removed` is the recorded list of
    `(document, sentence)` pairs the orchestrator actually removed; only those
    spans are exempt, so an ADDITIONAL deletion in the same file still needs a
    ledger row (F179).
    """
    errs = []
    pipeline_changed = {str(p) for p in (pipeline_changed or ())}
    base = sb / "base"
    if not base.is_dir() or not rev.is_dir():
        return errs
    _unreadable = []
    want, got = (_scope_tree_files(base, _unreadable),
                 _scope_tree_files(rev, _unreadable))
    # The A1 base is a whole-corpus copy, so it carries `base/code/`; revised
    # analysis code is written at `<sandbox>/code/` (p06 `_candidate_dest`),
    # never inside `revised/`. Comparing base/ to revised/ alone reported every
    # base code file as a DROPPED document while the real code area was never
    # checked at all (F178). Map the code area onto the base's `code/` side.
    _code_root = sb / CODE_DIR
    if _code_root.is_dir():
        for _rel, (_, _digest) in _scope_tree_files(_code_root, _unreadable).items():
            _key = f"{CODE_DIR}/{_rel}"
            got[_key] = (_key, _digest)
    for _rel in sorted(set(_unreadable)):
        # Fail closed: a file the guard cannot hash may have been rewritten
        # behind it (F101).
        errs.append(
            f"{_rel} cannot be read (unreadable, non-regular, or over the byte "
            f"budget), so the scope guard cannot prove it unchanged; make it "
            f"readable and re-run the check")
    if errs:
        return errs
    # Authorisation comes from STRUCTURED ledger fields only: a `file`/`files`/
    # `path` field (or a change/edit row's `file`) that names the changed file.
    # Searching the serialized JSON for the basename let a quoted sentence in
    # `evidence` ("the reviewer said main.docx is unclear") authorise an edit
    # to main.docx (F88).
    authorized = set()
    lp = rev / "revision_report.json"
    # Use the SAME reader the ledger contract/postcheck use: `read_json(...,
    # lenient=True)` accepts a fenced or prose-introduced agent document, and
    # `read_json` applies the regular-file/no-follow/byte budget. A bare
    # `json.loads` used to reject a lenient ledger here although
    # `revision_ledger_problems` had accepted it (a valid edit then failed the
    # scoped guard). The ledger may also be a mapping keyed by finding id; the
    # old text search found the file there, this structured reader must too.
    ledger_data = (read_json(lp, revive=False, lenient=True)
                   if lp.is_file() else None)
    if isinstance(ledger_data, list):
        ledger_rows = ledger_data
    elif isinstance(ledger_data, dict):
        ledger_rows = None
        for key in ("ledger", "findings", "coverage", "rows"):
            value = ledger_data.get(key)
            if isinstance(value, list):
                ledger_rows = value
                break
            if isinstance(value, dict):
                ledger_rows = list(value.values())
                break
        if ledger_rows is None:
            # A single row object, or a mapping keyed by finding id.
            if any(k in ledger_data for k in
                   ("id", "verdict", "final_status", "file", "files", "path",
                    "paths", "changed_files", "changes", "edits")):
                ledger_rows = [ledger_data]
            else:
                ledger_rows = [v for v in ledger_data.values()
                               if isinstance(v, dict)]
    else:
        ledger_rows = []
    for row in ledger_rows:
        if not isinstance(row, dict):
            continue
        # A row whose disposition is NOT an edit must authorize nothing: a
        # `false-positive` / `manual-required` / `discarded` row says the
        # reviser did not act on that finding, so using its `file` cell to
        # authorize a change bypassed the concern-scoped contract (F15). Only
        # an actionable disposition (a confirmed finding that was fixed, or a
        # final status recording the edit) can name a changed file. A row with
        # NO recognisable verdict keeps the historical path (the ledger
        # contract itself is enforced by `revision_ledger_problems`), but an
        # explicit rejection/drop is never an authorization.
        _verdict = _ledger_row_verdict(row)
        if _verdict and _verdict not in _SCOPED_ACTIONABLE_VERDICTS:
            continue
        if not _verdict:
            _raw_verdict = ""
            for _key in ("verdict", "final_status", "status", "disposition"):
                _raw_verdict = str(row.get(_key) or "").strip()
                if _raw_verdict:
                    break
            if re.match(r"(?i)^(?:reject|drop|not[\s_-]*applicable|n/?a|declin)",
                        _raw_verdict):
                continue
        for key in ("file", "files", "path", "paths", "changed_files"):
            value = row.get(key)
            values = value if isinstance(value, (list, tuple)) else [value]
            for item in values:
                if isinstance(item, dict):
                    item = item.get("file") or item.get("path")
                if isinstance(item, str) and item.strip():
                    authorized.add(item.strip())
        for key in ("changes", "edits"):
            for change in row.get(key) or []:
                if isinstance(change, str) and change.strip():
                    authorized.add(change.strip())
                    continue
                if not isinstance(change, dict):
                    continue
                for name in ("file", "path"):
                    item = change.get(name)
                    if isinstance(item, str) and item.strip():
                        authorized.add(item.strip())
    def _ledger_rel(value: str) -> str:
        # A Windows-style separator and an EXACT leading "./" are spellings of
        # the same relative path; the FILE NAME ALONE is not (F02), and neither
        # is "../outside/x" (the old lstrip("./") made it "outside/x").
        return strip_leading_dot_slash(value)
    authorized_paths = {_ledger_rel(p) for p in authorized}
    added = sorted(set(got) - set(want))
    dropped = sorted(set(want) - set(got))
    # A version-token rename (`main-4f3a9c1.docx` -> `main-9b2c7e4.docx`) is
    # the SAME document. Pair it by the stripped key ONLY when exactly one
    # dropped and one added path share that key; a collision means two real
    # documents (or a genuine drop + add) and the exact-path verdict stands.
    by_key_want, by_key_got = {}, {}
    for rel in dropped:
        by_key_want.setdefault(_doc_key(rel), []).append(rel)
    for rel in added:
        by_key_got.setdefault(_doc_key(rel), []).append(rel)
    renamed = []
    for key, olds in by_key_want.items():
        news = by_key_got.get(key) or []
        if len(olds) == 1 and len(news) == 1:
            renamed.append((olds[0], news[0]))
            dropped.remove(olds[0])
            added.remove(news[0])
    for rel in added:
        if is_author_to_complete_readme_name(Path(rel).name):
            # The hand-off README is the mode's own surface, not a reviewer-
            # requested manuscript document: a concern-scoped revision may
            # create it (or replace a previous round's copy) without a ledger row.
            continue
        errs.append(f"scoped revision added {rel!r}: a major/minor revision may not add a "
                    f"document (the reviewers asked for no new file)")
    for rel in dropped:
        if rel in pipeline_changed:
            # The orchestrator's own submission-surface strip removed it (the
            # attached-template link, platform junk, ...): the session could not
            # name it in its ledger.
            continue
        if is_non_shippable_name(Path(rel).name):
            # The orchestrator's PKG-1 strip deleted an OS stub / bytecode /
            # Word-owner file before the guard ran; it is not a document (F36).
            continue
        if is_non_submitted_readme_name(Path(rel).name):
            # README*.md/.txt is never submitted (AGENTS.md rule 9), and
            # hold_internal_readme_notes moves an internal note out of the
            # package; neither removal is a scoped-revision document drop.
            continue
        if is_author_to_complete_readme_name(Path(rel).name):
            # Items resolved: the README is deleted, and that is the goal.
            continue
        errs.append(f"scoped revision dropped {rel!r}: a major/minor revision may not remove a "
                    f"document; restore it")
    changed = [(rel, rel) for rel in sorted(set(want) & set(got))
               if want[rel][1] != got[rel][1]]
    changed += [(old, new) for old, new in renamed if want[old][1] != got[new][1]]
    for _old_rel, rel in sorted(changed, key=lambda pair: pair[1]):
        if is_author_to_complete_readme_name(Path(rel).name):
            continue
        if rel in pipeline_changed and _pipeline_change_is_explained(
                base, rev, rel, removed):
            continue
        if _ledger_rel(rel) not in authorized_paths:
            errs.append(f"scoped revision changed {rel!r} but the ledger carries no structured "
                        f"row naming THAT relative path (a `file`/`files`/`path` field): every "
                        f"edit must trace to a reviewer concern. A bare basename does not "
                        f"authorize a same-named document in another directory")
    return errs
POSTCHECK_HANDLERS.update({
    "feedback": postcheck_feedback,
    "concerns": postcheck_concerns,
    "response": postcheck_response,
})
REBUILD_HANDLERS.update({
    "feedback": lambda ctx, rec: materialize_feedback(ctx, int(rec["round"])),
    "concerns": lambda ctx, rec: materialize_concerns(ctx, int(rec["round"])),
    "response": lambda ctx, rec: materialize_response(ctx, int(rec["round"])),
})
def journal_final_target(ctx: Ctx) -> tuple:
    """(the package the submission is built from, a label for the prompt)."""
    mode = journal_mode_of(ctx)
    if journal_is_scoped(ctx):
        rid = rid_for_fresh(1, revise_vid(1))
        rec = ctx.run(rid)
        if rec is None or rec.get("status") != "done":
            die(f"the {mode} revision has no finished revision run ({rid} is "
                f"{(rec or {}).get('status', 'missing')}): finish the round before publishing a "
                f"submission package.")
        # Prefer the published winner under --root: the run's sandbox is scratch
        # once the round is complete, and `prune --yes` deletes it, so a later
        # `run` that re-assembles the submission package must read the winner.
        rrec = ctx.round_get(1) or {}
        win_rel = str(rrec.get("winner_dir") or "")
        # State data is untrusted path input: an absolute value discarded
        # ctx.root and `../` escaped it. Resolve and require containment.
        winner = contained_under_or_none(ctx.root, win_rel) if win_rel else None
        if winner is not None and winner.is_dir():
            return winner, f"the {mode} revision"
        sb = ctx.sandbox_of(rec)
        return sb / REVISED_DIR, f"the {mode} revision"
    pins = ctx.state.get("pinned") or []
    if pins:
        pin = pins[-1]
        return pinned_docs_dir(ctx, pin), f"the pinned champion {pin.get('id')}"
    return ctx.pristine, "the original (no round was pinned)"
def journal_final_version_id(ctx: Ctx) -> str:
    """The round-version id whose tracked changes belong to the submission.

    The scoped revision is `a2`; for modes 1-2 it is the pinned champion's own
    version (an `a1` champion has no redline -- the base did not change -- so
    nothing is copied). Empty when it cannot be resolved.
    """
    if journal_is_scoped(ctx):
        # The redline DIRECTORY is named for the round-version pair
        # (`redlines/r1_a2/...`), not for the run id (`r1_a2_revise`).
        return f"r{int(ctx.rounds_count())}_{revise_vid(1)}"
    pins = ctx.state.get("pinned") or []
    return str(pins[-1].get("id") or "") if pins else ""
def publish_journal_submission(ctx: Ctx, target: Path, label: str,
                               response_dir: Path = None) -> Path:
    """Assemble the JOURNAL SUBMISSION: the package minus the non-submitted areas.

    `raw_data/` (an INPUT: evidence) is never a submitted document, so the
    submission copy strips it (and the pipeline's own bookkeeping and revision
    auxiliaries) and includes the response-to-reviewers letter when the mode
    requires one. The analysis-code area `code/` is stripped with it -- it is
    revision content, but not part of the submission -- unless the recorded
    `submit_code` policy is `on` (see `submit_code_of`), and the author's own
    `README*.md` / `README*.txt` files are stripped unconditionally (they are
    the author's documentation, never manuscript content). The manifest records
    exactly what shipped, including what was dropped and why.
    """
    mode = journal_mode_of(ctx)
    final_dst = ctx.root / JOURNAL_SUBMISSION_DIR
    # Build the package in a sibling staging directory and swap it in only after
    # the copy, the strips and the manifest all succeed. The old code deleted the
    # previous journal_submission/ BEFORE copy_into(), so a failed or interrupted
    # publication destroyed the last good package the operator could resubmit
    # (F03).
    for leftover in ctx.root.glob(f".{final_dst.name}.staging-*"):
        # A previous failure keeps its partial tree for diagnosis; a new
        # publication reclaims it so failures cannot accumulate.
        rmtree_force(leftover)
    stage = final_dst.with_name(
        f".{final_dst.name}.staging-{os.getpid()}-{time.time_ns()}")
    if stage.exists():
        rmtree_force(stage)
    stage.mkdir(parents=True)
    # WHAT THE OPERATOR DECLARES AS SUBMITTED (2026-10-15): read the package's own
    # README BEFORE the copy, because that file is itself stripped as non-submitted
    # below. It may state the submitted set as a glob ("Only files whose names match
    # `cnb-*-[0-9a-f]{7}.@(docx|pdf)` will be submitted ... Submitted files must
    # not refer to any non-submitted files"). The assembly copy is what ships, so it
    # is narrowed to that set when the declaration is plausible -- otherwise
    # `journal_submission/` would carry `.tex`/`.bib` sources and figure assets the
    # journal never receives, and the PKG-2 scan below would treat a reference into
    # them as resolvable. A declaration that matches nothing is IGNORED with a
    # recorded reason, and everything dropped is listed in the manifest. The
    # pipeline-ADDED submission documents (the response letter, the marked-up
    # copies) are placed AFTER this filter and are never dropped by it.
    decl = declared_submission_set(target)
    dropped_by_declaration = []
    copy_into(target, stage, exclude_top=("work",), skip_aux=True,
              strip_bookkeeping=True, root=ctx.root)
    include_code = submit_code_of(ctx)
    non_submitted = tuple(EVIDENCE_DIRNAMES) + (() if include_code else (CODE_DIR,))
    for name in non_submitted:
        if (stage / name).exists():
            rmtree_force(stage / name)
    # The declaration filter runs AFTER the PKG-2 scan (F180): the scan's
    # declaration-aware index classifies a reference to a README-excluded file
    # as 'absent' (removable) only while the file is still present. Deleting it
    # first made the same pointer 'unknown' (PKG-3, an author action) and left a
    # dangling pointer in a shipped document -- silent for a `.md` document.
    # Snapshot the carried set now; the unlink is deferred below.
    declaration_keep = None
    declared_snapshot = []
    if decl.get("declared"):
        declaration_keep = set(decl.get("files") or [])
        declared_snapshot = [q.relative_to(stage).as_posix()
                             for q in sorted(stage.rglob("*")) if q.is_file()]
    response_files = []
    if response_dir is not None:
        for rel in (JOURNAL_RESPONSE_MD_REL, JOURNAL_RESPONSE_MAP_REL):
            src = response_dir / rel
            if src.is_symlink():
                # `is_file()`/copy2 follow the link: a response stage could
                # plant `RESPONSE_TO_REVIEWERS.md -> /etc/passwd` and have it
                # delivered in journal_submission/.
                die(f"refusing to publish {src}: it is a symlink, not a response "
                    f"document (a symlinked output is never package content)")
            try:
                # The LEAF check above is not enough: the agent-writable sandbox
                # can replace `response/` itself with a link to an outside
                # directory and copy2 then publishes those bytes (F181). Refuse
                # any symlinked parent component too.
                _refuse_symlinked_read_parent(src)
            except OSError as e:
                die(f"refusing to publish {src}: {e}. A response deliverable must "
                    f"be read from a real path inside its run sandbox, never through "
                    f"a symlinked directory")
            if src.is_file():
                out = stage / Path(rel).name
                shutil.copy2(src, out)
                response_files.append(out.name)
    if journal_needs_response(ctx) and not response_files:
        die(f"revision mode {mode!r} requires a response to reviewers, but the response stage "
            f"produced none: nothing was published to {final_dst.name}/. Run the response stage "
            f"(`run`) or retry it with `retry --run {rid_response(ctx.rounds_count())}`.")
    # Marked-up copies: a journal revision is usually submitted as the clean
    # manuscript PLUS the changes marked against what was submitted.
    # `run_redlines` writes them per version under redlines/<version>/from-original/.
    marked = []
    vid = journal_final_version_id(ctx)
    if vid:
        rd = ctx.root / REDLINE_DIRNAME / vid / "from-original"
        if rd.is_dir():
            out_dir = stage / "tracked_changes"
            for p in sorted(rd.iterdir()):
                if p.is_symlink():
                    die(f"refusing to publish tracked-changes entry {p}: it is a "
                        f"symlink (a link is never package content)")
                if p.is_file():
                    # NEVER overwrite the clean document: the marked-up copies
                    # go in their own folder beside it.
                    out_dir.mkdir(exist_ok=True)
                    shutil.copy2(p, out_dir / p.name)
                    marked.append(f"tracked_changes/{p.name}")
    # `name`, not `p.name`: `p` is the tracked-changes copy loop's variable
    # above, so the old generator raised UnboundLocalError whenever the guard
    # fired without any redline to copy (and otherwise named the last redline
    # file instead of the leaked area).
    left = sorted(name for name in non_submitted if (stage / name).exists())
    if left:
        die(f"the submission package still carries a NON-SUBMITTED area ({', '.join(left)}); "
            f"this is a pipeline bug -- report it before submitting anything.")
    # PKG-2: nothing that ships may point at what does not ship (AGENTS.md). The
    # areas THIS package lacks are exactly the ones a shipped file must not
    # refer into. The pointers are REMOVED from the shipped documents (the
    # sentence that carries one), and whatever the mechanical layer may not
    # touch -- a structural file, a sentence carrying a live citation field --
    # is reported as an author action; the assembly never fails on it.
    missing_areas = [name for name in EVIDENCE_DIRNAMES + (CODE_DIR,)
                     if not (stage / name).exists()]
    try:
        reference_strip = strip_dangling_references_in_dir(
            stage, missing_areas, "journal submission", warns=None,
            artifacts_dir=ctx.reports_dir,
            artifact_name="PKG2_journal_submission.json")
        dangling = reference_strip.get("remaining") or []
    except Exception as e:                                            # noqa: BLE001
        reference_strip = {"error": f"{type(e).__name__}: {e}"}
        dangling = non_submitted_reference_rows(stage, missing_areas)
    # The deferred declaration filter (F180): the strip above has now seen the
    # carried-but-not-submitted files while they were still present, so a
    # pointer at one was classified 'absent' and REMOVED instead of being left
    # in a shipped document as an unresolvable name. Files already dropped by
    # the README/owner/non-shippable sweeps stay listed (their entry in the
    # manifest is the record, not the unlink).
    if declaration_keep is not None:
        for rel in declared_snapshot:
            if rel in declaration_keep:
                continue
            q = stage / rel
            if q.is_file():
                q.unlink()
            dropped_by_declaration.append(rel)
    # The author's README files are never submitted (any depth), treated like
    # `code/` for submission purposes -- including a marked-up copy of one, so
    # this runs AFTER the tracked-change copies are placed. They stay in the
    # corpus/pin/winner; only this copy drops them, and the manifest names
    # every one.
    readme_dropped = []
    # A Word owner (lock) file is not a document and never part of a submission
    # (no submission pattern names one); the delivered folder carries only real
    # files, and the manifest names what was dropped.
    word_owner_dropped = []
    for q in sorted(stage.rglob("*")):
        if not q.is_file():
            continue
        if is_word_owner_name(q.name):
            word_owner_dropped.append(q.relative_to(stage).as_posix())
            q.unlink()
        elif is_non_submitted_readme_name(q.name):
            readme_dropped.append(q.relative_to(stage).as_posix())
            q.unlink()
    # The generic non-shippable sweep also runs on the SUBMISSION COPY: a legacy
    # or base pin that predates the stage-side sweep must not hand a `.pyc`, a
    # `.DS_Store` or a `:Zone.Identifier` stub to the journal. This is a derived
    # copy (the pin keeps its judged bytes), so the sweep is legal here.
    non_shippable_dropped = strip_non_shippable_files_in_dir(stage).get("removed") or []
    # A crashed PKG-2 engine is not a clean scan: record and print the failure
    # instead of publishing a copy that was never repaired with no trace (F182).
    reference_strip_error = (str(reference_strip.get("error") or "")
                             if isinstance(reference_strip, dict) else "")
    if reference_strip_error:
        print(f"[journal] WARNING: the PKG-2 dangling-reference scan could NOT run "
              f"({reference_strip_error}); the shipped copy is reported, not repaired "
              f"(recorded in journal_submission.json -> reference_strip_error)")
    manifest = hash_manifest(stage)
    if not (manifest.get("files") or {}):
        # An "assembled" submission with no file is not a submission: the
        # unchanged tree is left in place and the operator is told why (F188).
        die(f"the assembled {final_dst.name}/ would be EMPTY: every carried file was "
            f"excluded as non-submitted (README/owner/non-shippable sweep, the "
            f"declaration filter, or the stripped evidence/code areas)"
            + (f"; the README declared only {decl.get('patterns')!r}" if decl.get("declared")
               else "")
            + f". Nothing was published; the previous {final_dst.name}/ is unchanged.")
    # Build the record now, but do NOT publish it yet: a failed swap would
    # otherwise leave a record describing a package that was never installed
    # (R03). The write happens after os.replace(stage, final_dst) succeeds.
    record = {"mode": mode,
              "option": JOURNAL_MODES[mode]["option"],
              "label": JOURNAL_MODES[mode]["label"],
              "target": label,
              "source_package": (target.relative_to(ctx.root).as_posix()
                                 if is_within(target, ctx.root) else str(target)),
              "response_files": response_files,
              "marked_changes": marked,
              "raw_data_included": False,
              "code_included": bool(include_code),
              "readme_files_excluded": readme_dropped,
              "word_owner_files_excluded": word_owner_dropped,
              "non_shippable_files_excluded": non_shippable_dropped,
              # The operator's own declaration (its README) and what it
              # kept out of THIS copy.
              "declared_submission_patterns": list(decl.get("patterns") or []),
              "declared_submission_readme": decl.get("readme"),
              "declared_submission_ignored_reason": decl.get("ignored_reason"),
              "not_submitted_by_declaration": dropped_by_declaration,
              "removed_dangling_references": [
                  {"file": f["file"], "sentences": f["removed"]}
                  for f in (reference_strip.get("files") or []) if f.get("removed")],
              "removed_local_path_links": [
                  {"file": f["file"], "links": f["removed_links"]}
                  for f in (reference_strip.get("files") or [])
                  if f.get("removed_links")],
              "non_submitted_references": dangling,
              # PKG-3: names the submission carries NOWHERE. Reported,
              # never removed (`dangling` above is the removal set).
              "unresolvable_references": list(reference_strip.get("advisory") or []),
              # A scan that could not run left the shipped copy unrepaired: the
              # record says so instead of looking like a clean pass (F182).
              **({"reference_strip_error": reference_strip_error}
                 if reference_strip_error else {}),
              "manifest": manifest,
              "created": utcnow()}
    if readme_dropped:
        print(f"[journal] {len(readme_dropped)} README*.md/README*.txt file(s) are NOT submitted "
              f"(the author's own documentation, treated like {CODE_DIR}/): "
              + ", ".join(f"`{r}`" for r in readme_dropped[:6])
              + (" …" if len(readme_dropped) > 6 else ""))
    if word_owner_dropped:
        print(f"[journal] {len(word_owner_dropped)} Word owner (lock) file(s) are NOT "
              f"submitted (a Word by-product, not a document): "
              + ", ".join(f"`{r}`" for r in word_owner_dropped[:6])
              + (" …" if len(word_owner_dropped) > 6 else ""))
    if dropped_by_declaration:
        print(f"[journal] {len(dropped_by_declaration)} carried file(s) are NOT submitted: the "
              f"package's own `{(decl.get('readme') or 'README')}` declares only "
              + " / ".join(f"`{p}`" for p in decl.get("patterns") or [])
              + f" (every one is listed in the manifest as `not_submitted_by_declaration`); e.g. "
              + ", ".join(f"`{r}`" for r in dropped_by_declaration[:6])
              + (" …" if len(dropped_by_declaration) > 6 else ""))
    elif decl.get("ignored_reason"):
        print(f"[journal] NOTE: the package's README declares a submission rule that was IGNORED "
              f"({decl['ignored_reason']}); the copy keeps the pipeline's own submission model.")
    if dangling:
        print(f"[journal] {len(dangling)} reference(s) in the to-be-submitted files point into "
              f"an area this submission does NOT carry and could NOT be removed mechanically "
              f"(PKG-2) -- the journal cannot resolve them; the author must point at shipped "
              f"content (or submit the area, when it is one that can ship -- see "
              f"`set-submit-code`):")
        for r in dangling[:6]:
            print(f"  - {r['file']} line {r['line']}: `{r['reference']}`")
        if len(dangling) > 6:
            print(f"  - … and {len(dangling) - 6} more (see journal_submission.json)")
    _removed_refs = reference_strip.get("removed") or 0
    if _removed_refs:
        print(f"[journal] {_removed_refs} dangling reference(s) were REMOVED from the "
              f"to-be-submitted document(s) (a to-be-submitted file may not point at what the "
              f"submission does not carry); the removed sentences are recorded verbatim in "
              f"journal_submission.json:")
        for f in (reference_strip.get("files") or [])[:6]:
            if f.get("removed"):
                print(f"  - {f['file']}: {len(f['removed'])} sentence(s), e.g. "
                      f"`{str(f['removed'][0])[:120]}`")
    _removed_links = reference_strip.get("removed_links") or 0
    if _removed_links:
        print(f"[journal] {_removed_links} local-path link(s) (an attached Word template "
              f"pointing at somebody's own machine) were REMOVED from the submitted part(s); "
              f"the removed links are recorded in journal_submission.json:")
        for f in (reference_strip.get("files") or [])[:6]:
            for s in (f.get("removed_links") or [])[:2]:
                print(f"  - {f['file']}: {str(s)[:140]}")
    _advisory = reference_strip.get("advisory") or []
    if _advisory:
        print(f"[journal] {len(_advisory)} reference(s) name a file the package carries NOWHERE "
              f"(PKG-3) -- reported for the author, never removed (recorded in "
              f"journal_submission.json -> unresolvable_references):")
        for r in _advisory[:4]:
            print(f"  - {r.get('file')} line {r.get('line')}: `{r.get('reference')}`")
    # The new package is complete: archive the previous one by an atomic
    # rename, swap the staged tree in, and drop the archive only after the swap
    # succeeded. Any failure restores the previous package.
    backup = None
    if final_dst.exists():
        backup = final_dst.with_name(
            f".{final_dst.name}.previous-{os.getpid()}-{time.time_ns()}")
        os.replace(final_dst, backup)
    try:
        os.replace(stage, final_dst)
    except BaseException:
        if backup is not None and not final_dst.exists():
            os.replace(backup, final_dst)
        rmtree_force(stage)
        raise
    # Publish the record only once the new package is in place; a failed swap
    # above leaves the previous record describing the previous package (R03).
    write_json_atomic(ctx.root / "journal_submission.json", record)
    if backup is not None:
        rmtree_force(backup)
    return final_dst
def drive_journal_finalize(ctx: Ctx, *, cmd, timeout: int, jobs: int, retries: int,
                           manual: bool, nowait: bool, poll: int,
                           retry_backoff: int = 0, retry_backoff_max: int = 0) -> tuple:
    """The post-round journal step: the response letter (when required) + the
    submission package."""
    ensure_decision_write_quality(ctx)
    r = journal_finalization_round(ctx)
    target, label = journal_final_target(ctx)
    if not target.is_dir():
        die(f"the journal finalization has no package to publish ({target} does not exist); "
            f"finish the round first")
    response_dir = None
    if journal_needs_response(ctx):
        ph = {"cmd": cmd, "timeout": timeout, "jobs": jobs, "retries": retries,
              "manual": manual, "nowait": nowait, "poll": poll,
              "retry_backoff": retry_backoff, "retry_backoff_max": retry_backoff_max}
        rid = rid_response(r)
        rec = ctx.run(rid)
        done = bool(rec and rec.get("status") == "done"
                    and (ctx.sandbox_of(rec) / JOURNAL_RESPONSE_MD_REL).is_file())
        if not done:
            materialize_response(ctx, r, target=target, target_label=label)
            ok, paused = run_phase(ctx, [rid], label="journal response", **ph)
            if not ok:
                return False, paused
        rec = ctx.run(rid) or {}
        problem = required_writer_problem(ctx, rec)
        if problem:
            die("response publication blocked: " + problem)
        response_dir = ctx.sandbox_of(rec)
        # The letter is itself an LLM deliverable: an independent audit must
        # dispose every concern and every claim, and ONE repair pass applies the
        # confirmed defects (see p24; the repair edits only response/).
        if response_audit_of(ctx) == "on":
            _pre_repair_response = response_dir
            response_dir, _ok, _paused = run_response_deliverable_chain(
                ctx, r, response_dir, ph)
            if not _ok:
                return False, _paused
            # p25's acceptance receipt names the PRE-repair bytes. When the p24
            # repair changed the letter, audit the final bytes with the same
            # independent write-quality gate before they can ship (F017).
            try:
                _changed = (hash_manifest(response_dir / "response")
                            != hash_manifest(_pre_repair_response / "response"))
            except (OSError, ValueError):
                _changed = True
            if _changed:
                _final_rec = {"id": f"{rid_response_repair(r)}_final",
                              "kind": "response", "round": int(r), "status": "running"}
                try:
                    # p24 already owns the response's ONE bounded repair; this
                    # is the independent verification of those final bytes, not
                    # a second repair pass (F06-20261126).
                    audit_write_output(response_dir, _final_rec, cmd, timeout,
                                       output_rel="response", verify_only=True)
                except (OSError, ValueError, TypeError) as exc:
                    print(f"[journal] the repaired response did not pass the independent "
                          f"write-quality audit: {str(exc)[:400]}")
                    return False, False
    dst = publish_journal_submission(ctx, target, label, response_dir=response_dir)
    ctx.state.setdefault("journal", {})
    ctx.state["journal"].update({"mode": journal_mode_of(ctx),
                                 "submission_dir": dst.relative_to(ctx.root).as_posix(),
                                 "response": bool(response_dir),
                                 "response_audit": response_audit_of(ctx),
                                 "published_at": utcnow()})
    ctx.save_state()
    print(f"[run] journal submission assembled: {dst} "
          f"({len((hash_manifest(dst) or {}).get('files') or {})} file(s); raw_data/ excluded"
          + ("" if submit_code_of(ctx) else "; code/ excluded")
          + (f"; response letter included ({', '.join(sorted(p.name for p in dst.iterdir() if p.name.startswith('RESPONSE') or p.name == 'response_map.json'))})" if response_dir else "; no response letter (transfer mode)")
          + ")")
    return True, False
def postcheck(ctx: Ctx, rec: dict, source: str = "postcheck") -> bool:
    """Re-verify one attempt's deliverables and record its outcome.

    `source` names HOW the attempt was evaluated (an agent session, a re-check of
    a marker that was already on disk, an adoption, a manual paste) and travels
    into the attempt history, because "attempt 2" means something different when
    no second agent ran.
    """
    kind = rec["kind"]
    # ADOPT a completion signal that names this run but was written one
    # directory down (an `audit/_pipeline_done.json`, a judge sheet inside
    # `judge_review/`), BEFORE the handler reads it: the alternative is failing
    # an attempt whose work is complete on the file's ADDRESS, and paying a
    # whole rebuilt session for it. A stray signal that names another run or
    # stage is not touched -- the handler's own error names it instead.
    #
    # The same rule covers the stage's REQUIRED bookkeeping deliverables (a
    # reviser's `revision_report.json` written into the sandbox root instead of
    # `revised/`): adopt the file the session actually wrote, never author one.
    stray_notes = rescue_misplaced_deliverable(ctx, rec) + relocate_stray_signal(ctx, rec)
    handler = POSTCHECK_HANDLERS.get(kind)
    if handler is None:
        ok, errs, warns = False, [f"unknown run kind {kind!r}"], []
    else:
        try:
            ok, errs, warns, _ = handler(ctx, rec)
        except Exception as e:                                  # noqa: BLE001
            # An unexpected error while INSPECTING a run (a transient OSError on a
            # sandbox file, a malformed structure a handler did not anticipate) must
            # fail that RUN, not crash the orchestrator mid-round: the retry policy
            # rebuilds the sandbox and the operator keeps a resumable state.
            ok, errs, warns = False, [
                f"postcheck raised {type(e).__name__}: {e} "
                f"(treated as a failed attempt; the sandbox is rebuilt on retry)"], []
    if ok and kind == "response":
        quality_error = write_quality_problem(sb=ctx.sandbox_of(rec), kind=kind, rec=rec)
        if quality_error:
            ok = False
            errs = list(errs) + [quality_error + "; run the stage with an agent to audit it"]
    warns = list(warns) + stray_notes
    rec["postcheck"] = {"ok": ok, "errors": errs, "warnings": warns, "checked_at": utcnow()}
    rec["status"] = "done" if ok else "failed"
    # A STOPPED session is resumable if its CLI printed a session id (see
    # resume_gate): capture it here, at the single place every attempt's verdict
    # passes through. A repair session's id is deliberately NOT captured -- it is
    # the repair's session, not the stage's.
    if kind != "a1" and not str(source).startswith("artifact-repair"):
        sid = capture_agent_session_id(ctx, rec)
        if sid:
            rec["agent_session_id"] = sid
    # EVERY attempt is recorded, not only the last one: `postcheck`/`last_error`
    # are overwritten by the next attempt, so without this history a run that
    # failed twice reported one failure (see `attempt_history_lines`).
    # A version-producing stage is TRACKED the moment it is accepted: the
    # marked-up copies (`<name>.tracking-<baseline>.<ext>`, or their
    # `<name>.logging-<baseline>.<ext>` fallback when the tool failed) are
    # written BESIDE the documents the stage just produced and mirrored under
    # <root>/tracking/. The pass is code-only and never fatal -- a failure is a
    # warning on this attempt, never a failed stage (see the DIFFERENCE
    # TRACKING section).
    if ok and kind in TRACKING_STAGE_KINDS:
        note = track_after_stage(ctx, rec)
        if note:
            warns = list(warns) + [note]
            rec["postcheck"]["warnings"] = warns
    if ok:
        vid = freshness_vid(rec)
        if vid:
            try:
                rec["corpus_digest"] = recompute_corpus_digest(ctx, rec["round"], vid)
                rec["content_fingerprint"] = corpus_content_fingerprint(ctx, rec["round"], vid)
            except OSError as e:
                # An UNREADABLE candidate file (permissions, a lock, a vanished
                # path) must fail THIS attempt with an actionable message, not
                # crash the orchestrator mid-round with a traceback: the retry
                # rebuilds the sandbox and the operator keeps a resumable state.
                # The failure is named after the cause, because the console
                # truncates these lines.
                ok, rec["status"] = False, "failed"
                errs = list(errs) + [
                    f"the candidate corpus cannot be read/hashed ({type(e).__name__}: "
                    f"{e.strerror or e}) -- the run is retried, and the sandbox is rebuilt from "
                    f"the hash-verified base copy"]
        if ok:
            rec["finished"] = utcnow()
            rec["last_error"] = None
        else:
            rec["postcheck"]["ok"] = False
            rec["postcheck"]["errors"] = errs
            rec["last_error"] = "; ".join(errs)[:600]
    else:
        rec["last_error"] = "; ".join(errs)[:600]
    # Record AFTER the digest verification: this line used to run first, so the
    # attempt history stored `"ok": true` for the very attempt the digest then
    # failed.
    if kind != "a1":
        record_attempt(ctx, rec, ok, errs, warns, source=source)
    ctx.log("postcheck", rec["id"], "ok" if ok else "failed")
    return ok
# =====================================================================
# THE SANDBOX SELF-CHECK (`selfcheck --sandbox <dir> --stage <kind>`)
#
# The prompts tell every session to run this BEFORE it writes the completion
# marker (see `selfcheck_block`): it applies the postcheck's OWN detectors to
# the sandbox and prints what the postcheck would reject, while the session's
# context is still live. It exists because the two failure families below cost a
# whole rebuilt attempt each on the 2026-09-23 root -- a review that rewrote
# OUTLINE.md's 185 rows one cell short (its dispositions landed in the `summary`
# column, so every row "had an EMPTY disposition cell") and an audit that wrote
# its marker into `audit/`. Both are paperwork problems a session can fix in a
# minute and neither was visible to the session that produced it.
#
# It is a PRE-FLIGHT, deliberately not a second verdict: the checks that need
# the root's own state (the pristine-copy digests, the input manifests, the
# judge's label set, the package's corpus rules) stay in the postcheck, and the
# self-check says so. Everything it prints comes from the same function the
# postcheck calls, so the two can never disagree.
# =====================================================================
SELFCHECK_STAGES = ("rewrite", "guided_review", "cold_start_review", "review_audit", "audit", "revise",
                    "integrate", "judge",
                    # The journal-mode sessions are agent runs too: they had no
                    # pre-flight at all, so a missing marker, an empty letter or an
                    # inconsistent concern ledger was only discovered by the
                    # postcheck after the attempt.
                    "feedback", "concerns", "response",
                    # The journal audit/repair/draft sessions are agent runs too,
                    # and F042's self-check contract covers them: the five p24
                    # prompts carry the pre-flight and must be recognized here.
                    "concern_audit", "concern_repair", "response_draft",
                    "response_audit", "response_repair")
# --- the stage's own bookkeeping deliverables --------------------------------
# `required` FAILS an attempt when it is missing (the postcheck errors on it);
# `expected` is recorded as a warning. Two layers read this table: the rescue
# below (which moves a required file the session wrote one directory up into
# place) and the pre-flight, so a session learns about a missing or mis-filed
# deliverable while its context is still live. Manuscript documents are never in
# either list -- a rescue moves BOOKKEEPING only.
STAGE_DELIVERABLES = {
    "guided_review": {"required": (FINDINGS_REL,),
               "expected": (FINDINGS_MD_REL, "guided_review/round2/findings_extra.json",
                            VISUAL_ARTIFACT_REVIEW)},
    "cold_start_review": {"required": (COLD_START_FINDINGS_REL, COLD_START_COVERAGE_REL),
              "expected": (COLD_START_FINDINGS_MD_REL,)},
    "audit": {"required": ("audit/audit.json",),
              "expected": ("audit/AUDIT.md", "audit/DISPOSITION_AUDIT.md",
                           "audit/PROBE_AUDIT.md")},
    # The renamed stage shares the auditor's on-disk deliverables (`audit/`
    # keeps its name for existing roots and for the revision audit's inputs).
    "review_audit": {"required": ("audit/audit.json",),
                     "expected": ("audit/AUDIT.md", "audit/DISPOSITION_AUDIT.md",
                                  "audit/PROBE_AUDIT.md")},
    "feedback": {"required": (JOURNAL_CONCERNS_JSON_REL,),
                 "expected": (JOURNAL_CONCERNS_MD_REL,)},
    "concerns": {"required": (JOURNAL_CONCERNS_JSON_REL,),
                 "expected": (JOURNAL_CONCERNS_MD_REL,)},
    # BOTH response deliverables are REQUIRED: the letter IS the mode's
    # deliverable, and `postcheck_response`/the pre-flight already fail an
    # attempt without it. Listing it as EXPECTED made the table claim a warning
    # where the gate errors, and `rescue_misplaced_deliverable` (which only
    # adopts REQUIRED entries) would not move a letter written at the sandbox
    # root (F11).
    "response": {"required": (JOURNAL_RESPONSE_MAP_REL, JOURNAL_RESPONSE_MD_REL),
                 "expected": ()},
    "rewrite": {"required": (REWRITE_REPORT_REL,),
                "expected": (f"{REWRITTEN_DIR}/VISUAL_CHECK.md",
                             f"{REWRITTEN_DIR}/MANUAL_STEPS.md")},
    "revise": {"required": ("revised/revision_report.json",),
               "expected": (f"{REVISED_DIR}/REVISION_REPORT.md", f"{REVISED_DIR}/CHANGELOG.md",
                            f"{REVISED_DIR}/DIFF_LEDGER.md", f"{REVISED_DIR}/MANUAL_STEPS.md",
                            VISUAL_ARTIFACT_REVISED)},
    "integrate": {"required": (INTEGRATION_LEDGER_REL,),
                  "expected": (f"{INTEGRATED_DIR}/revision_report.json",
                               f"{INTEGRATED_DIR}/REVISION_REPORT.md",
                               f"{INTEGRATED_DIR}/CHANGELOG.md",
                               f"{INTEGRATED_DIR}/MANUAL_STEPS.md",
                               VISUAL_ARTIFACT_INTEGRATED)},
# A judge's sheet IS its completion signal, so it belongs to
    # `signal_search_dirs` (judge_review/) rather than to this rescue.
    "judge": {"required": (), "expected": ("judge_review/artifacts/VIS_visual.md",)},
}
def _prompt_rewrite_level(sb: Path) -> str:
    """The rewrite level THIS sandbox's prompt declares ("" when unreadable).

    The arm's level lives in the run record, not in the sandbox -- but the prompt
    states it verbatim ("=== THIS ARM'S LEVEL: STRUCTURAL ... ===" and "state the
    level on its own line, literally `Level: structural`"), so the session and
    its pre-flight can read it back and check the report against it.
    """
    text = read_text_bounded(sb / PROMPT_FILE)
    if text is None:
        return ""
    text = text[:20000]
    m = re.search(r"THIS ARM'S LEVEL:\s*(structural|sentence)", text, re.IGNORECASE)
    return m.group(1).lower() if m else ""
def _sandbox_handoff_mode(sb: Path) -> str:
    """The author-to-complete policy THIS sandbox's prompt states.

    The pre-flight is deliberately root-free (`selfcheck` needs no --root), so it
    cannot read `pipeline_config.json` the way the postcheck's
    `author_to_complete_mode_of(ctx)` does. Every stage prompt carries the
    policy's own block verbatim (`--author-to-complete readme` / `off`, or the
    document-mode placeholder rule), so the pre-flight reads the rule back from
    the sandbox. A sandbox with no readable prompt (a unit fixture, an old root)
    gets the documented default, `readme`.
    """
    text = read_text_bounded(Path(sb) / PROMPT_FILE) or ""
    if "--author-to-complete off" in text:
        return "off"
    if "--author-to-complete readme" in text:
        return "readme"
    if "PIPELINE HAND-OFF PLACEHOLDERS" in text:
        return "document"
    return DEFAULT_AUTHOR_TO_COMPLETE
def _zero_item_handoff_package(mode, marker) -> bool:
    """True when the readme policy and the marker agree no manual item is owed.

    The readme hand-off policy creates `README-AUTHOR-TO-COMPLETE.md` only when
    at least one item exists and deletes it when none remain, so expecting that
    file unconditionally warned on a compliant zero-item package (F17). The
    marker's `summary.manual_items` is the stage's own item count; a missing or
    non-integer count keeps the warning (the count is unknown, so the file may
    be owed). Non-readme modes keep their unconditional MANUAL_STEPS.md
    expectation.
    """
    if handoff_target(mode) != AUTHOR_TO_COMPLETE_README:
        return False
    summary = marker.get("summary") if isinstance(marker, dict) else None
    count = summary.get("manual_items") if isinstance(summary, dict) else None
    return is_int(count) and count == 0
def rescue_misplaced_deliverable(ctx: Ctx, rec: dict) -> list:
    """Move a REQUIRED bookkeeping deliverable the session wrote one level up.

    The exact analogue of `relocate_stray_signal`, for the same failure family
    that cost the 2026-09-23 root a whole session: work that happened, filed at
    the wrong address. A reviser whose `revision_report.json` sits in the sandbox
    root (or in its own `work/` scratch) instead of `revised/` used to FAIL the
    attempt -- and a rebuilt attempt re-reads the whole corpus to write the file
    again.

    Deliberately narrow: only the names in `STAGE_DELIVERABLES[...]["required"]`,
    only from the sandbox root or the session's OWN `work/` scratch (never from a
    read-only input area: `base/`, `non_revised/`, `guided_review/` for non-review
    stages, `audit/`, `self/`, `others/`, `target/`, `field/`), and
    never for a manuscript document -- a document belongs to the package's
    document set and is handled by the recovery layer, which knows the corpus.
    """
    kind = rec.get("kind")
    table = STAGE_DELIVERABLES.get(str(kind)) or {}
    sb = ctx.sandbox_of(rec)
    if not sb.is_dir():
        return []
    notes = []
    for rel in table.get("required", ()):
        target = sb / rel
        if str(rel) == SCORES_FILE or target.is_file():
            continue
        pkg = Path(rel).parent
        name = Path(rel).name
        # Where a session plausibly writes the file: the root, its own package's
        # work/ scratch, or the sandbox-level work/ (the rewrite/revise/integrate
        # layout's evidence directory).
        cands = [sb / name]
        if pkg != Path("."):
            cands.append(sb / pkg / "work" / name)
        cands.append(sb / "work" / name)
        src = next((c for c in cands if _usable_deliverable(c)), None)
        if src is None:
            continue
        src_rel = src.relative_to(sb).as_posix()
        # Never write through a symlinked package directory: the rescue runs
        # BEFORE the stage handler's symlinked-package refusal (F022).
        _walk = target
        _linked = None
        while _walk != sb and sb in _walk.parents:
            if _walk.is_symlink():
                _linked = _walk
                break
            _walk = _walk.parent
        if _linked is not None:
            notes.append(f"the `{name}` written to `{src_rel}` was NOT adopted: "
                         f"{_linked.relative_to(sb).as_posix()} is a symlink, so the move "
                         f"would write outside the sandbox")
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(target))
        except OSError as e:                                     # noqa: BLE001
            notes.append(f"the `{name}` written to `{src_rel}` could not be moved to `{rel}` "
                         f"({type(e).__name__}: {e}); it will not be read from there")
            continue
        notes.append(f"the required `{rel}` was written to `{src_rel}` instead of `{rel}`; it is "
                     f"ADOPTED (moved into place) -- the prompts pin the deliverable's path")
        print(f"  [warn] {rec.get('id')}: {notes[-1]}")
    return notes
def stage_source_gates(sb: Path, kind: str, pkg_dir: Path) -> tuple:
    """(errs, warns) for the ctx-free source gates of a package-producing stage.

    `add_stage_quality_checks` runs three gates that a SANDBOX can decide on its
    own -- the e-mail contact gate (`email_address_change_problems`), the opaque
    identifier gate (`fact_token_change_problems`) and the "no NEW finding-tier
    family" regression scan -- for rewrite, revise and integrate alike. The
    pre-flight ran only the regression scan, and only for revise, so a package
    that inferred an address, replaced a DOI without a verification row, or
    introduced a new finding-tier family passed the pre-flight and failed the
    postcheck. These are exactly the families a session can fix while its
    context is live.

    The root-state gates of the same function (`_check_pristine_copy`,
    `input_mismatches`, the content-edit policy, the caption/document checks)
    still run only in the postcheck: they need the run's plan and configuration,
    which the sandbox does not carry.

    `fixer_reclassified` is NOT passed here (the format-fix record lives in the
    run record): under `--format-fix` a rule the fixer itself introduced can
    therefore be reported by the pre-flight where the postcheck reclassifies it
    as the fixer's -- a stricter preview, never a missing one.
    """
    label = kind
    before = [(sb / ("self" if kind == "integrate" else "base"), "", ())]
    after = [(pkg_dir, "", CORPUS_EXCLUDE_TOP)]
    evidence = [(sb / a, "", ()) for a in ("non_revised", "raw_data", "base")
                if (sb / a).is_dir()]
    if kind == "integrate" and (sb / "others").is_dir():
        evidence.append((sb / "others", "", ()))
    errs, warns = [], []
    for gate in (email_address_change_problems, fact_token_change_problems):
        g_errs, g_warns = gate(before, after, pkg_dir, label, evidence_sources=evidence)
        errs.extend(g_errs)
        warns.extend(g_warns)
    fpol = read_json(sb / "format_policy.json", revive=False, lenient=True)
    r_errs, r_warns = scan_regression_problems(
        None, before, after, label, policy=fpol if isinstance(fpol, dict) else None)
    errs.extend(r_errs)
    warns.extend(r_warns)
    return errs, warns
def sandbox_selfcheck(sb: Path, kind: str, run_id: str = "", r: int = 0,
                      prompt_text: str | None = None) -> tuple:
    """(ok, errors, warnings) for the paperwork of one sandbox (read-only).

    `kind` is the run's stage; `run_id`/`r` are only used to CHECK the marker.

    Every detector below is the POSTCHECK'S OWN (called, never re-implemented),
    so the two verdicts agree on every family a sandbox can decide on its own.
    The families that need the run ROOT's state -- the pristine-copy digests,
    the input freshness, the run's content-edit and caption policies, the
    code-side evidence behind the judge's M20, the journal concern ledger and
    the split-review merge -- cannot run here by construction and stay in the
    postcheck. A pass here is a PREVIEW, never a certification, and the prompt
    says so.
    """
    kind = str(kind or "")
    errs, warns = [], []
    strict = _selfcheck_artifact_policy(sb) != "off"
    if kind not in SELFCHECK_STAGES:
        return False, [f"unknown stage {kind!r} (known: {', '.join(SELFCHECK_STAGES)})"], []
    # `round` stays None when the caller did not supply one: the marker's own
    # round is then not checked (a wrong ROUND is a detail the operator can see
    # in the marker, and reporting a mismatch against a round nobody claimed
    # would be noise).
    rec = {"id": run_id, "kind": kind, "round": (int(r) if r else None)}
    if not sb.is_dir():
        return False, [f"the sandbox {sb} does not exist"], []
    # The REVIEW prompt is read BEFORE the deliverables loop: it states the
    # round's review scope and (for a split round) this session's half, and
    # both decide whether the discovery phase's deliverables are owed at all.
    # It used to be read inside the findings branch, so the pre-flight demanded
    # the full package's discovery round -- including its `findings_extra.json`
    # warning -- from a formatting-writing or split-A session whose own prompt
    # forbids that phase.
    _prompt, _scope, _split, _review_part_b = "", "full", "off", False
    _no_discovery = False
    if kind == "guided_review":
        _prompt = (str(prompt_text) if prompt_text is not None
                   else (read_text_bounded(sb / PROMPT_FILE) or ""))
        _scope, _split, _review_part_b = review_prompt_scope(_prompt, sb)
        _no_discovery = (_scope != "full"
                         or (_split != "off" and not _review_part_b))
    # 1. the completion signal: it must be at the ROOT and it must name THIS run
    marker = marker_json(sb, kind)
    # The two repair runs write the marker of the stage they repair (their own
    # prompts' contract, and their postchecks check that stage): a pre-flight
    # that demanded "concern_repair"/"response_repair" would reject a compliant
    # attempt.
    _marker_stage = {"concern_repair": "concerns",
                     "response_repair": "response",
                     # The review-audit prompt writes the marker's historical
                     # stage name (`audit`), which `postcheck_audit` checks; the
                     # run kind is `review_audit`. The selfcheck must expect the
                     # SAME value the postcheck does, or a compliant attempt is
                     # told to write a marker the postcheck then rejects.
                     "review_audit": "audit"}.get(kind, kind)
    if kind == "judge" and not isinstance(marker, dict):
        # `postcheck_judge` treats scores.json as the judge's completion signal
        # and only WARNS about a missing marker; the pre-flight must not fail a
        # judge whose sheet the postcheck accepts (F187).
        warns.append(f"{MARKER_FILE} missing (scores.json alone is accepted as the "
                     f"judge signal)")
    else:
        _marker_checks(rec, marker, _marker_stage, errs, warns, sb=sb)
    # 2. the stage's own deliverables: the REQUIRED ones fail an attempt in the
    #    postcheck, the EXPECTED ones are warnings there too.
    table = STAGE_DELIVERABLES.get(kind) or {}
    def _adoptable_required(rel: str):
        """A stray copy `rescue_misplaced_deliverable` would move into place.

        Read-only preview of the postcheck's rescue: a required file written one
        level up is ADOPTED, not failed, so the pre-flight must say so instead
        of telling the session "the postcheck fails" (F189).
        """
        pkg = Path(rel).parent
        name = Path(rel).name
        cands = [sb / name]
        if str(pkg) != ".":
            cands.append(sb / pkg / "work" / name)
        cands.append(sb / "work" / name)
        return next((c for c in cands if _usable_deliverable(c)), None)
    for rel in table.get("required", ()):
        p = sb / rel
        if not p.is_file():
            src = _adoptable_required(rel)
            if src is not None:
                warns.append(f"{rel} is missing from its canonical path, but the postcheck "
                             f"ADOPTS `{src.relative_to(sb).as_posix()}` and moves it into "
                             f"place (`rescue_misplaced_deliverable`); do not duplicate it")
            else:
                errs.append(f"{rel} is missing (the postcheck fails an attempt without it)")
        elif p.stat().st_size == 0 and p.suffix.lower() in (".md", ".txt"):
            # A 0-byte report is not a deliverable: `postcheck_rewrite` rejects
            # it as EMPTY, so the pre-flight must not call it present (F186).
            errs.append(f"{rel} is EMPTY (structured output): the postcheck fails an "
                        f"attempt without its required content")
    # The manual list is the POLICY's file, not always MANUAL_STEPS.md (R01):
    # under `readme` (the default) C10/F16 rewrite the prompt to the README and
    # a compliant package carries no MANUAL_STEPS.md, which the postchecks
    # already accept (F21). The expectation must name the same file.
    _handoff_mode = _sandbox_handoff_mode(sb)
    _handoff_rel = handoff_target(_handoff_mode)
    for rel in table.get("expected", ()):
        expected = rel
        # The discovery round's extra-findings file belongs to a review pass
        # that OWES that phase. A formatting-writing round and a split-A
        # session are told not to run D0-D5, so warning that its file is
        # missing asks for work their own prompt forbids (the postcheck does
        # not warn either).
        if (kind == "guided_review" and _no_discovery
                and Path(expected).name == "findings_extra.json"):
            continue
        _is_manual_list = Path(rel).name == "MANUAL_STEPS.md"
        if _is_manual_list:
            expected = (Path(rel).parent / _handoff_rel).as_posix()
        if not (sb / expected).is_file():
            if _is_manual_list and _zero_item_handoff_package(_handoff_mode, marker):
                continue
            warns.append(f"{expected} is missing (reported by the postcheck as a warning)")
    # 3. any structured output that EXISTS must parse (the postcheck's own parse
    #    gate: a truncated sheet must never be reported as complete).
    for rel, p in structured_output_files(sb, {"kind": kind}):
        problem = _structured_problem_for(rel, p)
        if problem:
            errs.append(problem)
    # 4. the stage-specific contracts, each through the postcheck's own helper
    if kind == "guided_review":
        # The scope/split were read with the prompt above, BEFORE the findings
        # branch, so the state the preview starts from (no findings.json yet)
        # still knows a formatting-writing round and a split-A session owe no
        # discovery phase. `check_review_contract` verifies the corpus pointer,
        # the coverage table and the M1b long-form gate; it needs no pipeline
        # state, so the session gets the whole contract, not a summary of it.
        fj = read_json(sb / FINDINGS_REL, revive=False, lenient=True)
        if not isinstance(fj, dict):
            errs.append(f"{FINDINGS_REL} is missing or does not parse as a JSON object "
                        f"(it is the deliverable Phase 2 consumes)")
        elif not isinstance(fj.get("findings"), list):
            errs.append(f"{FINDINGS_REL} has no 'findings' list")
        else:
            check_review_contract(None, sb, fj, errs, warns, scope=_scope, split=_split)
        # The discovery round's D0-D5 contract, unless THIS session's own prompt
        # says the phase is not its job (the formatting-writing scope, or the
        # mechanical half of a split review).
        if not _no_discovery:
            _derrs, _dwarns = discovery_contract_problems(sb)
            errs.extend(f"discovery round: {d}" for d in _derrs)
            warns.extend(f"discovery round: {d}" for d in _dwarns)
        # Re-derive the M20 seed from the read-only base/ the review was given,
        # exactly as the postcheck does: a deleted or emptied
        # `work/FORMAT_SCAN.json` must not make the preview disagree with the
        # gate (R02). The scan is code-side, not root state, so the preview can
        # run it; only a failed scan falls back to the sandbox's own copy.
        m20_seed_rows = None
        if (sb / "base").is_dir():
            try:
                fpol = read_json(sb / "format_policy.json", revive=False, lenient=True)
                info = scan_format_in_sources(
                    [(sb / "base", "", ())],
                    policy=fpol if isinstance(fpol, dict) else None)
                m20_seed_rows = [r for r in (info.get("rows") or []) if isinstance(r, dict)]
            except Exception:                                      # noqa: BLE001 -- preview only
                m20_seed_rows = None
        report = artifact_quality_report(sb / GUIDED_REVIEW_DIR,
                                         require_files=True,
                                         m20_seed_rows=m20_seed_rows)
        for rel, problems in sorted(report.items()):
            for p in problems:
                errs.append(f"decision artifact {rel}: {p}")
        for rel, notes in sorted(artifact_quality_notes(sb / GUIDED_REVIEW_DIR).items()):
            for n in notes:
                warns.append(f"decision artifact {rel}: {n}")
        if word_docs_present([sb / "base"]):
            check_visual_artifact(sb / VISUAL_ARTIFACT_REVIEW,
                                  f"the visual-inspection record {VISUAL_ARTIFACT_REVIEW}",
                                  errs, warns, sandbox=sb, render_roots=[sb / GUIDED_REVIEW_DIR])
    elif kind == "cold_start_review":
        # The cold-start session's own detectors, verbatim: the checked inventory and
        # the finding shapes AND the reproduction pass, so a computation that
        # does not reproduce is caught while the session is still live.
        perrs, pwarns, findings = _cold_start_contract_problems(sb)
        errs.extend(perrs)
        warns.extend(pwarns)
        errs.extend(cold_start_coverage_problems(sb))
        if findings:
            repro = cold_start_reproduction(sb, findings)
            for r in repro["results"]:
                if r["status"] == "mismatch":
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the re-run of `{r['script']}` "
                                f"printed {r['produced']!r} where the finding declares "
                                f"{r['declared']!r} -- the declared computation does not "
                                f"reproduce")
                elif r["status"] in ("missing", "timeout", "failed", "empty", "no-jail"):
                    _what = ("is missing" if r["status"] == "missing"
                             else "was NOT re-run because no verifier jail is available on this "
                                  "host (agent-written code is never run with host access)"
                             if r["status"] == "no-jail" else r["status"])
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` "
                                f"{_what}"
                                + (f" ({r['detail']})" if r["detail"] else ""))
                elif r["status"] == "skipped-over-budget":
                    errs.append(f"{COLD_START_FINDINGS_REL} {r['row']}: the verifier `{r['script']}` "
                                "was NOT re-run because the aggregate verifier budget was "
                                "exhausted -- an unexecuted declared computation is not a verified "
                                "one; declare fewer or faster verifiers, or drop the verifier and "
                                "file the row as evidence")
    elif is_review_audit_kind(kind):
        aj = sb / "audit" / "audit.json"
        if not aj.is_file():
            errs.append("audit/audit.json is missing: the auditor's dispositions are the "
                        "deliverable the revisers consume")
        else:
            _audit = read_json(aj, revive=False, lenient=True)
            errs.extend(audit_artifact_problems(
                _audit,
                [str(f.get("id") or "").strip() for f in _frozen_review_findings(sb)
                 if str(f.get("id") or "").strip()],
                expected_round=rec.get("round"), base_dir=sb / "base"))
            # The coverage table is part of the contract the postcheck enforces:
            # `postcheck_audit` appends `audit_coverage_problems` to the same
            # disposition problems, so the pre-flight must run it too. It did
            # not, and the 2026-11-01 audit's first attempt wrote a 28-of-41
            # coverage table that this check called clean and the postcheck
            # then rejected 14 problems on -- the session had no way to see it
            # before writing the marker ("all requirements verified manually").
            errs.extend(audit_coverage_problems(
                _audit, _frozen_review_findings(sb), sb=sb))
        if not (sb / "audit" / "AUDIT.md").is_file():
            warns.append("audit/AUDIT.md (the human-readable disposition record) is missing")
        errs.extend(probe_audit_problems(sb))
    elif kind in ("feedback", "concerns"):
        # The concern ledger (schema + verbatim quotes) and, for a scoped
        # ledger, the finding list it produces are ctx-free: the pre-flight calls
        # the postcheck's OWN detectors. What still needs the run root (the
        # staging of the original feedback against the evidence area, the
        # pristine copies) stays in `postcheck_feedback`/`postcheck_concerns`.
        data = journal_ledger_problems(None, sb, errs, warns,
                                       require_seed=(kind == "feedback"))
        if kind == "feedback":
            errs.extend(feedback_files_problems(sb))
        else:
            # The finding list the single revision session consumes: its own
            # ctx-free half of `postcheck_concerns`. The pre-flight used to check
            # only the ledger schema, so an unusable finding list passed it.
            ferrs, fwarns, _counts = concerns_finding_list_problems(sb, data)
            errs.extend(ferrs)
            warns.extend(fwarns)
    elif kind == "response":
        # The same sandbox-local detectors the response postcheck runs (F184):
        # a missing concern block, an invented change file or a letter claim the
        # map does not carry is caught while the session can still fix it.
        errs.extend(response_local_problems(sb))
    elif kind in ("rewrite", "revise", "integrate"):
        pkg = output_dir_of(rec)
        d = sb / pkg
        if not (d.is_dir() and any(d.iterdir())):
            errs.append(f"{pkg}/ is empty: this stage's deliverable is the candidate package it "
                        f"writes there")
        # The classified TODO inventory is a postcheck ERROR family for EVERY
        # package-producing stage (`add_stage_quality_checks` runs
        # `manual_todo_gate` for rewrite, revise and integrate alike): the
        # 2026-11-01 revise arm was told "the paperwork checks passed" 23 seconds
        # before the postcheck failed it on thirteen duplicate ids.
        # `manual_todo_problems` is the gate's read-only half -- it does not
        # rewrite MANUAL_TODO.csv from a session that is only inspecting a
        # package.
        terr, twarn = manual_todo_problems(d)
        errs.extend(terr)
        warns.extend(twarn)
        # The other ctx-free postcheck gates of the same stage family: the e-mail
        # and identifier fact gates and the finding-tier regression scan. A
        # package that inferred an address or introduced a new finding-tier
        # family must not pass the pre-flight.
        sgerr, sgwarn = stage_source_gates(sb, kind, d)
        errs.extend(sgerr)
        warns.extend(sgwarn)
        if kind == "revise":
            # The ledger contract: one row per finding id the reviser had to
            # resolve. This is the check that failed every attempt of two real
            # revise sessions (their rows lived under a key the reader did not
            # know); it now runs BEFORE the marker too.
            frozen = findings_from_sandbox(sb, sandbox_audit_record(sb))
            # Coerce every id exactly like frozen_finding_ids(): a numeric
            # `{"id": 1}` used to be dropped here while the postcheck required
            # "1", so the pre-flight certified a ledger the postcheck rejected
            # (F075).
            ids = []
            for f in frozen:
                fid = str(f.get("id") or "").strip()
                if fid and fid not in ids:
                    ids.append(fid)
            total = len(ids) if (sb / FINDINGS_REL).exists() else None
            lerrs, lwarns = revision_ledger_problems(d, ids, total,
                                                     "revised/revision_report.json")
            errs.extend(lerrs)
            warns.extend(lwarns)
            # Pre-flight parity for the removal accounting: the postcheck fails
            # a ledger that reports a removed finding sentence as `fixed`. The
            # pre-flight reports the same verdict as a warning because it cannot
            # see the orchestrator's own dangling-reference removals (they live
            # in the run record, not in the sandbox); the postcheck is
            # authoritative.
            _removals = finding_removal_problems(
                sb / "base", d, frozen,
                final_status=revision_ledger_final_status(d))
            _rerr, _rwarn = finding_removal_messages(_removals, "revised/")
            warns.extend(_rerr + _rwarn)
            # PRE-FLIGHT PARITY for the two postcheck families that failed the
            # neohet reviser: deliverable validation and the "no new finding-tier
            # family" regression. The postcheck runs both; a selfcheck that omits
            # them reported "the paperwork checks passed" on a package the
            # postcheck then rejected. The pre-flight applies the same detectors
            # to the same declared submitted set, so the two verdicts agree.
            mod = _format_module()
            if mod is not None:
                targets = _validation_targets(d)
                if targets and targets != [d]:
                    vrep = mod.validate_paths(targets, timeout=VALIDATE_TEX_TIMEOUT)
                    for row in vrep.get("results") or []:
                        if row.get("kind") == "docx" and row.get("ok") is False:
                            first = (row.get("errors") or [row.get("detail") or "invalid"])[0]
                            errs.append(f"VALIDATION: {Path(row['file']).name} is not a valid "
                                        f"DOCX: {first}")
                # The regression scan already ran in `stage_source_gates`, for
                # this stage and the other two package kinds alike.
            # PRE-FLIGHT PARITY, fourth family: the M30 source-hierarchy ledger.
            # `postcheck_revise` fails a package whose seeded M30 rows carry no
            # disposition, and the 2026-11-01 revise arm lost its second attempt
            # to exactly that while this pre-flight said "the paperwork checks
            # passed". `frozen` is this branch's own frozen list, read above.
            merr, mwarn = m30_hierarchy_problems(sb, frozen, pkg=pkg)
            errs.extend(merr)
            warns.extend(mwarn)
        if kind == "integrate":
            donors = [p.name for p in sorted((sb / "others").iterdir()) if p.is_dir()] \
                if (sb / "others").is_dir() else []
            led = integration_ledger_report(d, donors, expect_both_levels=False)
            if led["rows"] and led["missing_artifact"]:
                errs.append(f"integrate: {len(led['missing_artifact'])} ledger row(s) carry no "
                            f"`artifact` (a before/after pair for a small row, an outline diff "
                            f"for a large row) -- the row cannot be re-checked")
            # The postcheck's OWN Rule 1B detectors, verbatim: this pre-flight
            # used to check only the artifact and the parse, so a ledger the
            # postcheck hard-fails (an unverified port, a missing revalidated
            # verdict, a blank verdict) previewed as a pass (F127).
            if led["rows"]:
                if led["missing_verdict"]:
                    errs.append(f"integrate: {len(led['missing_verdict'])} ledger row(s) carry "
                                f"no `verdict` (port / keep-self / synthesize / "
                                f"ignore-cosmetic) -- without it no row is classified as an "
                                f"edit, so Rule 1B cannot be enforced")
                if led["invalid_verdict"]:
                    errs.append(f"integrate: {len(led['invalid_verdict'])} ledger row(s) carry a "
                                f"`verdict` outside port / keep-self / synthesize / "
                                f"ignore-cosmetic -- an unclassified row is not a disposed "
                                f"difference: " + "; ".join(led["invalid_verdict"][:4]))
                if led["invalid_size"]:
                    errs.append(f"integrate: {len(led['invalid_size'])} ledger row(s) carry a "
                                f"`size` outside small / large -- the size-class requirement "
                                f"cannot be read: " + "; ".join(led["invalid_size"][:4]))
                if led["legacy_ports"]:
                    errs.append("integrate: DIFF_LEDGER.md has no `revalidated` column but "
                                "carries port/synthesize row(s) -- Rule 1B forbids editing an "
                                "unverified item; record the column and the confirmed/rejected "
                                "verdict")
                elif led["legacy_no_revalidated"]:
                    warns.append("integrate: legacy DIFF_LEDGER.md has no `revalidated` column; "
                                 "new runs must record one (this legacy ledger is not treated "
                                 "as a port)")
                elif led["missing_revalidated"]:
                    errs.append(f"integrate: {len(led['missing_revalidated'])} ledger row(s) "
                                f"carry no `revalidated` verdict (Rule 1B requires "
                                f"confirmed/rejected per item)")
                if led["invalid_revalidated"]:
                    errs.append(f"integrate: {len(led['invalid_revalidated'])} ledger row(s) "
                                f"carry a `revalidated` value other than confirmed/rejected: "
                                + "; ".join(led["invalid_revalidated"][:4]))
                if led["invalid_ports"]:
                    errs.append(f"integrate: {len(led['invalid_ports'])} port/synthesize row(s) "
                                f"lack `revalidated: confirmed` -- Rule 1B forbids editing an "
                                f"unverified item: " + "; ".join(led["invalid_ports"][:4]))
            if not led["rows"]:
                # SAME policy as `postcheck_integrate`: with donors the ledger
                # must account for each one, so a header-only/unparseable table
                # is an ERROR there and must not preview as a warning (F185).
                _msg = (f"{INTEGRATION_LEDGER_REL} carries no ledger row (a "
                        f"header-only or unparseable table cannot account for any "
                        f"difference; the per-difference artifacts, the size classes "
                        f"and the finding-effect column cannot be checked)")
                if donors:
                    errs.append(f"integrate: {_msg} -- every donor needs at least "
                                f"its no-difference row")
                else:
                    warns.append(_msg)
            # Contract: the round's frozen discovery list is reconciled by id --
            # a resolution cannot be lost between the revise arm and the
            # integrated package.
            seed_ids = ([str(f.get("id")) for f in
                         discovery_findings_of(sb / DISCOVERY_SEED_DIR)]
                        if (sb / DISCOVERY_SEED_DIR).is_dir() else [])
            errs.extend(discovery_ledger_reconciliation_problems(
                sb / INTEGRATION_LEDGER_REL, seed_ids))
        if kind == "rewrite":
            level = _prompt_rewrite_level(sb)
            if level and (sb / REWRITE_REPORT_REL).is_file():
                declared = None
                _report = read_text_bounded(sb / REWRITE_REPORT_REL)
                declared = (re.search(r"(?im)^\s*(?:[-*]\s*)?LEVEL\s*[:=]\s*"
                                      r"(structural|sentence)\b",
                                      _report[:4000]) if _report else None)
                if declared is None:
                    warns.append(f"rewrite: REWRITE_REPORT.md does not state the arm's level "
                                 f"({level!r}) on its own line (`Level: {level}`)")
                elif declared.group(1).lower() != level:
                    errs.append(f"rewrite: REWRITE_REPORT.md declares level "
                                f"{declared.group(1).lower()!r} but this arm is {level!r} -- the "
                                f"round stages one structural and one sentence-level arm so the "
                                f"pool has both kinds of difference")
        # W-12's language pass: one row per change plus one coverage row per step.
        # The postcheck routes both families through `strict_dispositions(ctx)`
        # (`check_language_pass`); the pre-flight has no Ctx, so it reads the
        # same recorded policy from the enclosing run root (F113).
        lp = language_pass_report(d)
        if not lp["present"]:
            (errs if strict else warns).append(
                f"{kind}: no work/R6_language.md -- the L1-L11 language pass is a "
                f"required artifact of every package-producing stage: one row per change "
                f"plus one coverage row per step (including the steps that changed "
                f"nothing)")
        elif lp["missing"]:
            (errs if strict else warns).append(
                f"{kind}: the language pass covers {11 - len(lp['missing'])}/11 steps; no "
                f"coverage row for {', '.join(lp['missing'])} (a step with no row is an "
                f"unaudited step)")
        visual = {REWRITTEN_DIR: VISUAL_ARTIFACT_REWRITTEN,
                  REVISED_DIR: VISUAL_ARTIFACT_REVISED,
                  INTEGRATED_DIR: VISUAL_ARTIFACT_INTEGRATED}.get(pkg)
        if visual and d.is_dir() and word_docs_present([d]):
            check_visual_artifact(sb / visual, f"the visual-inspection record {visual}",
                                  errs, warns, sandbox=sb, render_roots=[d])
    elif kind == "judge":
        sj = scores_json_of(sb, kind)
        jr = sb / "judge_review"
        if not (jr.is_dir() and any(p.is_file() for p in jr.rglob("*"))):
            errs.append("judge_review/ is missing or empty: the corpus inventory and the sweep "
                        "artifacts are required there")
        if sj is None:
            errs.append("scores.json is missing from the sandbox root or does not parse as a "
                        "JSON object")
        else:
            # The sheet's own schema, ledger arithmetic and coverage map, through
            # the postcheck's validator. The issued labels ARE the sandbox's
            # `field/` directories, and the session's opaque token is the sheet's
            # own target_id (the postcheck holds the real value); what this
            # reproduces exactly is everything the session can get wrong.
            labels = {p.name: p.name for p in sorted((sb / "field").iterdir())
                      if p.is_dir()} if (sb / "field").is_dir() else {}
            token = sj.get("target_id")
            jrec = {"id": run_id or sb.name, "kind": "judge",
                    "round": (int(r) if r else None), "label_map": labels,
                    "judge_target_token": token, "target_id": token,
                    "judge_index": sj.get("judge_index"),
                    "contract": JUDGE_CONTRACT_VERSION}
            verrs, vwarns = validate_judge_sheet(sj, jrec)
            errs.extend(verrs)
            warns.extend(vwarns)
            # Contract v5: the judge's OWN discovery pass (one disposed file per
            # side), reproduced from THIS sandbox so the session's pre-flight
            # reports exactly what the postcheck would reject.
            derrs, dwarns = judge_discovery_problems(sb, jrec)
            errs.extend(derrs)
            warns.extend(dwarns)
        if word_docs_present([sb / "target", sb / "field"]):
            check_visual_artifact(jr / "artifacts" / "VIS_visual.md",
                                  f"the visual-inspection record {VISUAL_ARTIFACT_JUDGE}",
                                  errs, warns, sandbox=sb, render_roots=[jr])
        # THE JUDGE'S OWN M20 MUST CATCH THE TARGET'S FMT-CL1. The postcheck
        # derives the rows from `code_side_evidence` (which needs the root's
        # caption/profile policy); the FORMAT scan needs only the policy file the
        # sandbox already carries, and `seed_format_policy_file` ships the
        # `cover_letter` block precisely so a session can reproduce FMT-CL1. The
        # FMT-CL1 detector reads nothing else from the policy.
        _fpol = read_json(sb / "format_policy.json", revive=False, lenient=True)
        _fmt = scan_format_in_sources([(sb / "target", "", CORPUS_EXCLUDE_TOP)],
                                      policy=_fpol if isinstance(_fpol, dict) else None)
        _cl_rows = [r for r in ((_fmt or {}).get("rows") or [])
                    if str(r.get("rule") or "").upper() in COVER_LETTER_STAMP_RULES]
        if _cl_rows:
            errs.extend(judge_cover_letter_artifact_problems(sb, _cl_rows))
    return (not errs), errs, warns
def cmd_selfcheck(args) -> None:
    """`selfcheck`: print the postcheck's paperwork verdict for one sandbox."""
    sb = Path(args.sandbox).expanduser().resolve()
    ok, errs, warns = sandbox_selfcheck(sb, args.stage, args.run_id or sb.name,
                                        args.round or 0)
    print(f"SELF-CHECK  stage={args.stage}  sandbox={sb}")
    for w in warns:
        print(f"  [warn] {w}")
    for e in errs:
        print(f"  [FAIL] {e}")
    if ok:
        print(f"  [ok]   the paperwork checks passed: the postcheck's own detectors found "
              f"nothing to reject"
              + (" (content checks that need the pipeline root still run at postcheck time)"
                 if not warns else ""))
        raise SystemExit(0)
    print(f"  {len(errs)} problem(s): fix them, re-run this check, and write the completion "
          f"marker LAST (the postcheck reads the same files)")
    raise SystemExit(1)
