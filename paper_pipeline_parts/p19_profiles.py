# Part 19/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals.
# This part carries NO module docstring on purpose: the loader executes every
# part in the paper_refine_pipeline module's own globals, and a module-level string
# literal would REPLACE that module's `__doc__` with this file's text (the
# pre-existing parts made the same choice for the same reason).
#
# EXECUTION PROFILES and the GUIDED-REVIEW switch.
#
# Two operator-facing policies live here; both are recorded at `setup`, frozen
# into the root (rule 11) and never consulted from the maintained checkout.
#
# 1. `--execution-profile high|medium`
#
#    Every stage prompt inlines a large, elaborative rule payload.  That payload
#    is cheap on a frontier model with a very large context window and expensive
#    on a deployment whose per-call budget is small: a single-GPU 27B model
#    (~100k tokens) does not fail on the manuscript, it fails on the INSTRUCTION
#    PAYLOAD.  Every session is handed ~115 KB of stage prompt before it reads one
#    word of the paper, and the same ~115 KB is re-sent on every step of an agent
#    loop.  The observed cost of a short manuscript was 1,589 model calls and
#    110.8M prompt tokens (median call ~72k prompt tokens).
#
#    `high` (the default) is the pipeline exactly as it was: every rule is
#    inlined in every session, and `--execution-profile high` is byte-identical to
#    running without the flag at all.
#
#    `medium` keeps every rule but stops INLINING the elaborative ones.  Each
#    stage prompt carries the stage contract, the finding schema, the completion
#    marker and the capacity discipline, and the long rule sections it used to
#    paste are written once to `INSTRUCTIONS/PROFILE_RULES.md` in the session
#    sandbox and referenced.  The rules are not dropped, weakened or summarised:
#    the same bytes ship in the root, the prompt says they are mandatory and
#    authoritative, and a session consults a section with a bounded read when its
#    stage needs it.  The postchecks are unchanged, so coverage is unchanged --
#    the difference is where the instructions live, not what they demand.
#
#    The profile is a PAYLOAD choice, not a model-class claim: it is valid for
#    any model whose per-call instruction budget makes inlining expensive (a
#    small window, a harness-capped call, a cost/latency budget), and neither the
#    contract nor the paged file asserts anything about the model or its window.
#    `medium` and `high` are NORMATIVELY EQUIVALENT (AGENTS.md rule 12): every
#    rule block `high` inlines is carried verbatim by the medium prompt or by
#    its paged file, in prompt order; the only profile-only text is this
#    profile's own operating guidance (the capacity contract, the read policy,
#    the pointer sentences and the subordination declaration), it declares itself
#    subordinate to the stage contract and to the contradiction rule, and it can
#    never add a rule, relax one, or assert a property of the run.  The paged
#    file is written in the order the pointers occur in the prompt, so a session
#    that reads it in full reads the same rules in the same sequence `high`
#    inlines; the tests carry the equivalence check
#    (`.paper_test/test_execution_profile.py`).
#
# 2. `--guided-review on|off` (and `--no-guided-review`)
#
#    The round's GUIDED review (the M1-M36 / J1-J5 pass) and the
#    cold-start review (the cold, unanchored discovery pass) are independent
#    finding-generating roles.  `--no-guided-review` runs the cold-start review
#    ALONE: its X-9xx rows become the round's frozen finding list, and the guided
#    review's whole class is recorded as a NAMED GAP (rule 8) -- in the frozen
#    review view every downstream stage reads, in the audit and revision prompts,
#    in `state.json` and in the run's own record.  Nothing is silently zeroed: the
#    gap states which checks nobody ran.
#
# Terminology: the checklist pass is the GUIDED REVIEW, recorded as the run kind
# `guided_review`, the run id `r<r>_guided_review` and the area `guided_review/`;
# the cold, unanchored pass is the COLD-START REVIEW (`cold_start_review` /
# `r<r>_cold_start_review` / `cold_start_review/`).  The `high` profile's
# byte-identity guarantee is about the RULES, not these identifiers: it holds for
# a root set up under the same vocabulary (see `.paper_test/test_execution_profile.py`).

from __future__ import annotations

# ---------------------------------------------------------------------------
# Recorded policy names (see `p00_prelude.py` for the constants the CLI uses)
# ---------------------------------------------------------------------------

# The vocabulary lives in p00 (the CLI resolves its choices there); this module
# must not carry a second copy of it.
PROFILE_HIGH, PROFILE_MEDIUM = EXECUTION_PROFILES
PROFILE_INSTRUCTIONS_DIR = "INSTRUCTIONS"
PROFILE_RULES_REL = f"{PROFILE_INSTRUCTIONS_DIR}/PROFILE_RULES.md"

#: The sections `medium` pages out of a stage prompt, by the block they replace.
PROFILE_RULES_HEADER = """# PROFILE RULES — the execution profile `medium` of this pipeline run

This file is the MANDATORY, AUTHORITATIVE rule text for the session whose
prompt points at it.  The prompt carries your stage contract, your deliverable
and the completion marker; this file carries the long rule sections the prompt
used to paste inline.

Every section below is the EXACT text `--execution-profile high` inlines at the
same position of the same stage prompt.  This profile MOVES the rule text into
this file; it does not summarise, shorten, merge, reorder or extend a rule, and
the sections are written in the order their pointers occur in your prompt.  If a
section ever seems to disagree with your stage contract, the prompt's
CONTRADICTION RULE decides -- never this header and never the read policy.

READ POLICY (this is the point of the file — do not read it cover to cover):

  * Before you start, read the section your stage needs for the first item you
    work on, not all of them.
  * To find a section: `grep -n '^## ' INSTRUCTIONS/PROFILE_RULES.md`
  * To read one: `sed -n '<start>,<end>p' INSTRUCTIONS/PROFILE_RULES.md`, in
    slices of at most about 200 lines.
  * A section you never open still binds you where your stage's contract names
    it.  "I did not read that section" is not a defence for a deliverable your
    prompt requires.

Nothing here relaxes a postcheck.  Every artifact, coverage row and evidence
rule your prompt names is still required.
"""

#: The compact contract `medium` puts at the top of every stage prompt.
MEDIUM_PROFILE_CONTRACT = """=== EXECUTION PROFILE: medium — READ THIS FIRST ===

This run states the stage contract inline and PAGES the long rule sections to
`INSTRUCTIONS/PROFILE_RULES.md` (see the pointers below), so the instruction
payload of every model call stays bounded.  This block is operating guidance for
a paged run: it restates no rule and it changes none.

  1. WORK IN BOUNDED STEPS. Locate with `grep -n`, read with `sed -n` in slices
     of at most about 200 lines, and do not read extra material merely "for
     context".  This is guidance on HOW to read, never a limit on WHAT you must
     read: a stage instruction that requires reading a whole file, package or
     donor set (for example the rewrite's whole-base read or the integrator's
     whole-donor read) still binds you in full.
  2. WRITE INCREMENTALLY, IN THE DELIVERABLE'S OWN FORMAT. Create each
     deliverable file as soon as you have its first row and keep it up to date,
     so a session that runs out of context still leaves work on disk.  A growing
     table, log or notes file may be appended to; a JSON document must stay ONE
     valid document at every write (keep it valid, or write it whole when
     complete), because the postcheck rejects a malformed file and a partial
     append is not a deliverable.
  3. DO NOT RE-READ material you already have FOR CONTEXT: cite it from your own
     notes/artifacts; two identical context reads are one wasted step.  This is a
     reading-economy hint, never a limit on the stage's own re-validation: the
     step that re-opens the cited location before applying a finding or porting a
     donor item still binds you.
  4. THE DELIVERABLES ARE THE STAGE. Your prompt names them; a stage that does
     all its analysis but cannot close its deliverables has FAILED (this is the
     observed failure mode of a truncated session).
  5. THE PAGED RULES ARE BINDING. A pointer like
     `[PROFILE RULES — SECTION: see INSTRUCTIONS/PROFILE_RULES.md]` replaces
     rule text that this profile does not inline. Read the section your stage
     needs; it is authoritative and it is not optional.
  6. THE POSTCHECKS ARE UNCHANGED. Every artifact, coverage row and evidence
     rule still applies: this profile changes where the instructions live, not
     what they demand.

This block is SUBORDINATE to the stage contract.  Where this block and the stage
text seem to disagree, the CONTRADICTION RULE below decides, and a
reading-economy hint never relaxes a stage obligation.
"""

#: The contract for a prompt in which NOTHING was paged: the sentences that
#: point at `INSTRUCTIONS/PROFILE_RULES.md` and its pointers are omitted, so a
#: session is never told to read a file this stage never wrote (F200).
MEDIUM_PROFILE_CONTRACT_INLINE = MEDIUM_PROFILE_CONTRACT.replace(
    "This run states the stage contract inline and PAGES the long rule sections to\n"
    "`INSTRUCTIONS/PROFILE_RULES.md` (see the pointers below), so the instruction\n"
    "payload of every model call stays bounded.  This block is operating guidance for\n"
    "a paged run: it restates no rule and it changes none.\n\n", "").replace(
    "  5. THE PAGED RULES ARE BINDING. A pointer like\n"
    "     `[PROFILE RULES — SECTION: see INSTRUCTIONS/PROFILE_RULES.md]` replaces\n"
    "     rule text that this profile does not inline. Read the section your stage\n"
    "     needs; it is authoritative and it is not optional.\n", "").replace(
    # ... and the list must stay 1..N: deleting item 5 left a 4 -> 6 jump (F172).
    "  6. THE POSTCHECKS ARE UNCHANGED.",
    "  5. THE POSTCHECKS ARE UNCHANGED.")

#: One stage's prompt pointer, substituted for a paged rule section.
PROFILE_POINTER_TMPL = (
    "[PROFILE RULES — {section}: this rule section is NOT inlined by the "
    "`medium` execution profile. It is MANDATORY and it is authoritative. "
    "Read it in {rel} (section `{section}`) with `grep -n '^## '` then "
    "`sed -n`, in a slice of at most ~200 lines, before the work it governs.]")

#: The literal marker a pointer is recognized by.  Operator/profile data is
#: inlined verbatim into the prompt, so the same bytes in a note would forge a
#: pointer to a section the pager never wrote (wave-2 F187).  Inline text gets
#: the marker rewritten; the paged rule blocks keep it byte-for-byte.
_PROFILE_POINTER_MARK = "[PROFILE RULES — "
_PROFILE_POINTER_LITERAL = "[PROFILE RULES (literal) — "


def _neutralize_pointer_markers(text: str, blocks) -> str:
    """Make the pointer syntax inert in prompt text that is not a rule block.

    `page_stage_prompt` recognizes a pointer by `_PROFILE_POINTER_MARK`.  Only
    the blocks it MOVES may carry that syntax (they become the real pointers);
    everywhere else -- a venue profile's per-limit note, a source line -- the
    marker is literal data and must not read as a mandatory-read instruction.
    Block bodies are located by their exact text so they stay byte-identical.
    """
    spans = []
    for _title, body in blocks or ():
        if not isinstance(body, str) or not body:
            continue
        start = 0
        while True:
            i = text.find(body, start)
            if i < 0:
                break
            spans.append((i, i + len(body)))
            start = i + 1
    if not spans:
        return text.replace(_PROFILE_POINTER_MARK, _PROFILE_POINTER_LITERAL)
    spans.sort()
    out, pos = [], 0
    for m in re.finditer(re.escape(_PROFILE_POINTER_MARK), text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.append(text[pos:m.start()])
        out.append(_PROFILE_POINTER_LITERAL)
        pos = m.end()
    out.append(text[pos:])
    return "".join(out)

#: The named gap a round records when `--no-guided-review` skipped the
#: guided review.  It is written into the frozen review view, so every
#: downstream session reads the same statement instead of an empty directory.
GUIDED_REVIEW_GAP = (
    "guided review NOT RUN this round (`--no-guided-review`): the round's "
    "general checklist pass (M1-M36/J1-J5 and the D0-D5 discovery round) was "
    "not performed, so every class it owns is UNREVIEWED here. The cold-start "
    "review's independent, generic pass is the only discovery source of this "
    "round; its coverage.md states what it actually examined.")

#: The named gap for the supported `--no-guided-review --no-cold-start-review`
#: configuration, where NO review source runs at all. The GUIDED_REVIEW_GAP
#: text above would falsely claim the cold-start review produced the round's
#: findings (F078).
BOTH_REVIEWS_OFF_GAP = (
    "no review source ran this round (`--no-guided-review` and "
    "`--no-cold-start-review`): neither the guided general checklist pass "
    "(M1-M36/J1-J5 and the D0-D5 discovery round) nor the cold-start review's "
    "independent discovery pass was performed, so every review-owned class is "
    "UNREVIEWED here. Only rewrite and integration candidates compete, and the "
    "round is a recorded NAMED GAP that is never reported clean.")

GUIDED_REVIEW_OFF_NOTE = """=== THIS ROUND HAS NO GUIDED REVIEW (operator policy) ===

`--no-guided-review` was set at setup: the round's general checklist pass
(M1-M36 / J1-J5 and its D0-D5 discovery round) DID NOT RUN.  The frozen finding
list you were given is the cold-start review's independent, generic output
(X-9xx/X-9xxx rows: X-901..X-999, or X-9001..X-9999 when there are more than 99)
and nothing else.

What that means for you:

  * The M1-M36 / J1-J5 classes are a RECORDED GAP this round, not a clean
    result. Nobody examined them. Do not treat their absence from the finding
    list as evidence that the corpus is clean, and do not report "no findings"
    for one of those classes.
  * Your mandate is unchanged in kind: dispose (audit) or resolve (revise, in
    a re-validation ledger row) every frozen X-9xx/X-9xxx id you were given.
  * This gap is recorded in the run's state and in the frozen
    `guided_review/findings.json` coverage table. It is not yours to close.
  * The guided review's own surfaces DO NOT EXIST this round:
    `guided_review/artifacts/` and `guided_review/work/` carry no seeded
    sweep tables, because no sweep ran. The disposition mandate's list of
    seeded tables (M18, M19, M20, M4/NUMBERS_LEDGER, M8, M24, GLOSSARY,
    IDENTIFIERS, PLACEHOLDERS, PLACEHOLDER_LOOKUP, OUTLINE, CLAIM_STRENGTH,
    M2_references, M30) therefore has nothing to dispose here: record the
    M1-M36/J1-J5 classes as the named gap above, and do not invent a table,
    an artifact or a disposition for one.
"""


def execution_profile_of(ctx) -> str:
    """The root's recorded execution profile (`high` when the key is absent).

    A root created before the feature carries no key and keeps the inline
    profile, which is what `high` means.
    """
    raw = str((getattr(ctx, "cfg", None) or {}).get("execution_profile") or "").strip().lower()
    if raw and raw not in (PROFILE_HIGH, PROFILE_MEDIUM):
        die(f"pipeline_config.json records execution_profile {raw!r}, which is not one of "
            f"{PROFILE_HIGH}, {PROFILE_MEDIUM}. Fix it in pipeline_config.json "
            f"(or re-run `setup --execution-profile <mode>`).")
    return raw or PROFILE_HIGH


def guided_review_of(ctx) -> str:
    """Is the round's GUIDED (checklist) review stage part of the plan?

    `on` unless the operator turned it off.  A root without the key -- every
    root created before this feature -- plans the guided review exactly as
    before.
    """
    raw = str((getattr(ctx, "cfg", None) or {}).get("guided_review")
              or "").strip().lower()
    if raw and raw not in ("on", "off"):
        die(f"pipeline_config.json records guided_review {raw!r}, which is not one of "
            f"on, off.")
    return raw or "on"


def guided_review_enabled(ctx) -> bool:
    return guided_review_of(ctx) != "off"


def _stage_contract_header(profile: str) -> str:
    return MEDIUM_PROFILE_CONTRACT if profile == PROFILE_MEDIUM else ""


def pageable_rule_blocks(venue_profile, author_to_complete: str) -> list:
    """The role-INDEPENDENT rule blocks every stage prompt may inline.

    `page_stage_prompt` replaces only the blocks that actually OCCUR in a given
    stage's prompt, so one list serves every builder: the review uses the
    defect-class rule, the reviser uses the language-pass rule, and neither is
    handed the other's text.  A role-specific variant (a visual-inspection block
    for one artifact, a Zotero ledger for one stage) is left inline on purpose:
    it is small, and it is the rule most likely to be mis-applied out of context.
    """
    prof = venue_profile
    blocks = [
        ("DEFECT CLASS RULE", defect_class_rule(prof)),
        ("STANDING EXEMPTIONS", standing_exemptions_text(prof)),
        ("PLACEHOLDER RULE", placeholder_rule_text(author_to_complete)),
        ("AUXILIARY FILES", AUX_FILES_RULE),
        ("DERIVED OUTPUTS", derived_outputs_rule(prof)),
        ("VALIDATION", VALIDATION_RULE),
        ("SHARED DECISION RULES", shared_blocks()),
        ("ATTACHED REVIEW BRIEF", attached_head(prof) + "\n" + attached_phase1(prof)),
        ("ATTACHED REVISION BRIEF", attached_head(prof) + "\n" + ATTACHED_PHASE2),
        ("LANGUAGE PASS", LANGUAGE_PASS_RULE.replace(
            "@@R6_PATH@@", "revised/work/R6_language.md")),
        ("LANGUAGE PASS", LANGUAGE_PASS_RULE.replace(
            "@@R6_PATH@@", "integrated/work/R6_language.md")),
        ("DIFFERENCE LEDGER", DIFF_LEDGER_RULE),
        ("RE-VERIFICATION BEFORE PORTING", INTEGRATION_REVALIDATION_RULE),
        ("RE-VALIDATION BEFORE EDITING", REVALIDATION_RULE),
        ("AUDIT ADDS NO FINDINGS", AUDIT_NO_NEW_FINDINGS),
    ]
    # Rule 1D's writer-side gates: they are role-scoped, so add each rendered
    # variant; page_stage_prompt moves only the body that actually occurs.
    for kind in sorted(WRITE_SELF_CHECK_ROLE_NAMES):
        blocks.append(("WRITER PRE-WRITE SELF-VERIFICATION",
                       write_pre_verification_block(kind)))
        blocks.append(("WRITER POST-WRITE SELF-AUDIT",
                       write_post_self_audit_block(kind)))
    return blocks


def _stage_rules_rel(sb: Path, stage: str) -> str:
    """The paged-rules path for THIS stage in `sb`.

    A sandbox normally carries exactly one stage, so the documented
    `INSTRUCTIONS/PROFILE_RULES.md` is used. The revision audit and the bounded
    repair are auxiliary sessions that run in the REVISE sandbox, though: a
    plain overwrite replaced the reviser's nine paged sections with the audit's
    one, and the revise `PROMPT.md` still pointed at the truncated file
    (PR6F7-036). When the existing file was written for another stage, use a
    stage-specific sidecar and point the auxiliary prompt at it, leaving the
    reviser's file byte-identical.
    """
    base = sb / PROFILE_RULES_REL
    try:
        # Do not read THROUGH a planted `INSTRUCTIONS -> /outside` link: the
        # writer below refuses to page into it, and this probe must not be a
        # read-side escape either.
        if (sb / PROFILE_INSTRUCTIONS_DIR).is_symlink():
            return PROFILE_RULES_REL
        if base.is_file() and not base.is_symlink():
            head = read_text_bounded(base)
            if head is None:
                # Over the agent-output budget (or no longer a regular file):
                # treat it as another stage's/unusable file rather than reading
                # the whole thing into memory before slicing. An auxiliary
                # stage must still get its OWN sidecar: returning the reviser's
                # relative path let it overwrite the reviser's paged file
                # (PR6F7-036).
                if stage in ("revision_audit", "revision_repair"):
                    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(stage)).strip("_") or "stage"
                    return f"{PROFILE_INSTRUCTIONS_DIR}/PROFILE_RULES_{safe}.md"
                return PROFILE_RULES_REL
            if f"_Stage: {stage}_" not in head[:4096]:
                safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(stage)).strip("_") or "stage"
                return f"{PROFILE_INSTRUCTIONS_DIR}/PROFILE_RULES_{safe}.md"
    except OSError:
        pass
    return PROFILE_RULES_REL


def page_stage_prompt(sandbox, text: str, blocks, stage: str,
                      profile: str = PROFILE_HIGH,
                      contradiction_rule: str = CONTRADICTION_RULE) -> str:
    """`medium` only: page the elaborative rule blocks out of an assembled prompt.

    `blocks` is an ordered list of `(section_title, block_text)` pairs -- the
    exact strings the builder just substituted (or appended).  Each one that
    occurs in `text` is replaced by a pointer to
    `INSTRUCTIONS/PROFILE_RULES.md` (or, when the sandbox already carries
    another stage's paged file, to that stage's own
    `INSTRUCTIONS/PROFILE_RULES_<stage>.md` -- see `_stage_rules_rel`), and
    every such block is written to that file under its own `## <section>`
    heading, in the order the pointers occur in the prompt.

    This is a MOVE, not a rewrite (AGENTS.md rule 12): each block's text is
    written byte-for-byte, and the only transformation is the demotion of a
    level-2 heading that would otherwise end the section; the prompt keeps a
    pointer in the block's own position, so expanding the pointers in place
    reconstructs the `high` prompt's rule sequence exactly.  The profile-only
    text added by this function is exactly the capacity contract, the read
    policy, the pointer sentences and the subordination declaration; it declares
    itself subordinate to the stage contract, so the paged run and the inlined
    run resolve a conflict the same way.

    `high` pages nothing: the prompt is the pipeline's original text plus the
    contradiction rule, which every stage prompt carries under every profile
    (the rule names no stage, mode, round or bookkeeping file, so it cannot
    break a judge's blinding).
    """
    # Operator-supplied venue values carry their own `@@` sequences (F97): decode
    # them before paging, and decode the block bodies too, because a paged
    # section is written from the body a builder handed over.
    text = restore_venue_literals(text)
    blocks = [(title, restore_venue_literals(body)) for title, body in blocks]
    # Profile notes/source lines are inlined into this prompt (and, under
    # `medium`, into the paged file).  A note that carries the pointer syntax
    # must NOT become a pointer or a mandatory-read line (F187/F58): neutralize
    # the marker in the prompt AND in every block body.  The genuine pointers
    # are inserted below, after this pass, so they are unaffected.  `high` gets
    # the same neutralisation because it inlines the same data.
    text = _neutralize_pointer_markers(text, ())
    blocks = [(title, _neutralize_pointer_markers(body, ()))
              for title, body in blocks]
    # The operator's author placeholder (when set) is a stage-wide contract: a
    # package that carries the exact string for author-only information is
    # ACCEPTED, so every role must know it before it reads the stage text.
    _author_tokens = author_tokens_at(sandbox)
    if _author_tokens:
        text = text.rstrip() + "\n\n" + author_placeholder_rule(_author_tokens)
    author_block = ("" if str(stage) == "judge"
                    else author_instructions_prompt_block(sandbox))
    if profile != PROFILE_MEDIUM:
        prompt = ensure_external_content_rule(contradiction_rule + text)
        return inject_author_instruction_block(prompt, author_block)
    from pathlib import Path

    sb = Path(sandbox)
    rel = _stage_rules_rel(sb, stage)
    # Longest first: a block that contains another must be replaced before the
    # shorter one can eat a piece of it.  This is the REPLACEMENT order only;
    # the file is written in PROMPT order below.
    ordered = sorted(((t, b) for t, b in blocks if b and isinstance(b, str)),
                     key=lambda tb: -len(tb[1]))
    sections = []          # (title, body), in replacement order
    # Section titles are the pointer's identity, so two blocks that share a
    # title must not share a heading: the first keeps the title and each later
    # one gets a suffix. Without this both pointers named one `## SAME` heading,
    # the file was reordered to replacement order, and a section-bounded read
    # could not select the block its pointer named (F201).
    title_counts: dict = {}
    for title, body in ordered:
        if body not in text:
            continue
        title_counts[title] = title_counts.get(title, 0) + 1
        section = title if title_counts[title] == 1 \
            else f"{title} [{title_counts[title]}]"
        text = text.replace(body, PROFILE_POINTER_TMPL.format(
            section=section, rel=rel))
        sections.append((section, body))
    if sections:
        instr = sb / PROFILE_INSTRUCTIONS_DIR
        # The sandbox is agent-writable: a planted `INSTRUCTIONS -> /outside`
        # symlink made the atomic temp and the final replace run OUTSIDE the
        # sandbox (F32). Refuse any non-directory / link, then re-check.
        if instr.is_symlink() or (instr.exists() and not instr.is_dir()):
            die(f"refusing to page the profile rules: {PROFILE_INSTRUCTIONS_DIR}/ is a "
                f"symlink or not a directory in the session sandbox ({sb}). Remove it and "
                f"re-run.")
        instr.mkdir(parents=True, exist_ok=True)
        if instr.is_symlink() or not instr.is_dir():
            die(f"refusing to page the profile rules: {PROFILE_INSTRUCTIONS_DIR}/ became a "
                f"symlink or a non-directory while preparing ({sb}).")
        parts = [PROFILE_RULES_HEADER.replace(PROFILE_RULES_REL, rel),
                 f"_Stage: {stage}_\n"]
        # PROMPT ORDER, not replacement order: a session that reads the file in
        # full must meet the sections in the sequence the pointers occur, exactly
        # as `high` inlines them, and any positional wording inside a moved block
        # then points at the same neighbour it points at in `high`.  The pointer
        # positions in the ASSEMBLED text are that order (they survive the
        # replacement of the other blocks); the replacement order is only the
        # longest-first order that keeps a nested block from being eaten.
        def _pointer_pos(title: str) -> int:
            return text.find(PROFILE_POINTER_TMPL.format(
                section=title, rel=rel))
        for title, body in sorted(sections, key=lambda tb: _pointer_pos(tb[0])):
            # A paged body may itself carry `## ` headings (the attached
            # review/revision brief starts with `## Phase 1` / `## Phase 2`).
            # Writing those unchanged made the pointer's section end at the
            # first embedded heading, so a heading-bounded read of
            # `## <title>` lost the rest of the very block it named. Demote
            # level-2 headings inside the body; the only `## ` headings left
            # in PROFILE_RULES.md are then the section titles the pointer
            # names.
            body = re.sub(r"(?m)^## (?=\S)", "### ", str(body))
            # The EXACT block text, including its trailing newline: the
            # expansion test in `.paper_test/test_execution_profile.py`
            # re-inserts each section at its pointer and must reproduce the
            # high prompt's rule sequence (AGENTS.md rule 12); trimming the
            # block here would join it to the next block on expansion.
            parts.append(f"\n## {title}\n\n{body}\n")
        # The TARGET can itself be a directory (or a planted link) in a reused
        # agent-writable sandbox; `write_text_atomic` then raised an unhandled
        # IsADirectoryError instead of the intended fail-closed message (F023).
        target = sb / rel
        if target.is_symlink() or (target.exists() and not target.is_file()):
            die(f"refusing to page the profile rules: {rel} is a symlink or not a "
                f"regular file in the session sandbox ({sb}). Remove it and re-run.")
        write_text_atomic(target, "".join(parts))
    # The profile contract first (the capacity discipline is the profile's
    # point), then the contradiction rule every stage prompt carries; the
    # contract defers to it explicitly, so the profile block is governed by the
    # same conflict-resolution order `high` uses (AGENTS.md rule 12).
    contract = _stage_contract_header(profile)
    if contract:
        # No section written means no pointer and no paged file: use the
        # inline-only variant instead of naming a file this prompt never wrote.
        contract = (contract.replace(PROFILE_RULES_REL, rel) if sections
                    else MEDIUM_PROFILE_CONTRACT_INLINE)
    prompt = contract + ensure_external_content_rule(contradiction_rule + text)
    return inject_author_instruction_block(prompt, author_block)


# ---------------------------------------------------------------------------
# `--no-guided-review`: the frozen review view a round runs on when the
# guided review did not run.
# ---------------------------------------------------------------------------

def _frozen_review_doc(r: int, gap: str = GUIDED_REVIEW_GAP) -> dict:
    """The `guided_review/findings.json` the downstream contracts read, gap declared."""
    coverage = []
    # The synthesized view is what the AUDITOR reads, and `audit_coverage_problems`
    # requires one row per M1-M36 / J1-J5 check. Deriving the table from the same
    # constant (rather than a hand-copied prefix) keeps the two contracts from
    # drifting apart (F02).
    for cid in AUDIT_COVERAGE_CHECKS:
        coverage.append({"check": cid,
                         "disposition": f"unable — {gap}",
                         "detail": "no guided-review session ran this round"})
    return {
        "round": int(r),
        "submission_dir": "base",
        "guided_review": "off",
        "named_gap": gap,
        "findings": [],
        "coverage": coverage,
    }


def _cold_start_findings_md(rows: list, level: int = 1) -> str:
    """Render schema-valid cold-start X-9xx rows for the readable deliverables.

    The cold-start finding schema has no `title` (p03's COLD_START_DIRECTIVES
    defines id/location/category/check/severity/evidence/explanation/status/
    verifier), so the old `r.get('title') or '(untitled)'` renderer discarded
    every field a reader needs. The machine-readable JSON always carried the
    row; these two markdown files are the human-readable copy, so they must
    carry the row's own identity, location, check, severity and evidence.

    `level` is the nesting depth of the finding's OWN bullet (1 = top level).
    Every field, the Verifier included, is indented one level further so none of
    them escapes the finding's list item; the parameter used to be ignored and
    the Verifier was emitted at column 0, becoming a sibling top-level item
    (F179).
    """
    if not rows:
        return "- (none)"
    # A finding bullet at depth N, its fields as a child list one level deeper.
    depth = max(1, int(level or 1))
    bullet = "  " * (depth - 1)
    field = bullet + "  "
    blocks = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        rid = str(row.get("id") or "").strip()
        if not rid:
            continue
        severity = str(row.get("severity") or "").strip()
        check = str(row.get("check") or "").strip()
        location = str(row.get("location") or "").strip()
        evidence = " ".join(str(row.get("evidence") or "").split())
        explanation = " ".join(str(row.get("explanation") or "").split())
        status = str(row.get("status") or "").strip()
        title = " ".join(str(row.get("title") or "").split())
        label_bits = [b for b in (severity, check) if b]
        # The cold-start schema has no title; a row that carries one anyway (a
        # caller-supplied/frozen row) still displays it, and a schema-valid row
        # displays its severity/check instead of the old "(untitled)".
        headline = title or (" / ".join(label_bits) if label_bits else "finding")
        lines = [f"{bullet}- {rid} — {headline}", ""]
        if title and label_bits:
            lines.append(f"{field}- Check: {' / '.join(label_bits)}")
        if location:
            lines.append(f"{field}- Location: {location}")
        if evidence:
            lines.append(f"{field}- Evidence: {evidence}")
        if explanation:
            lines.append(f"{field}- Explanation: {explanation}")
        if status:
            lines.append(f"{field}- Status: {status}")
        verifier = row.get("verifier")
        # A verifier that COMPUTED 0 is a real result; a truthiness test
        # dropped it from the markdown while the JSON row carried it (F28).
        if isinstance(verifier, dict) and verifier.get("computed") is not None:
            lines.append(f"{field}- Verifier: `{verifier.get('script')}` -> "
                         f"`{verifier.get('computed')}`")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) if blocks else "- (none)"


def synthesize_frozen_review(ctx, r: int, sb) -> dict:
    """Write the round's frozen review view into `sb` from the COLD-START review's findings.

    `--no-guided-review` leaves the round without a review sandbox.  Every
    consumer downstream of it (the auditor, each reviser, the integrator's
    X-* reconciliation, the reports) reads one interface: `guided_review/findings.json`
    plus `guided_review/round2/findings_extra.json`.  This writes that interface, with
    the cold-start review's X-9xx rows in the discovery file exactly where the merge
    puts them on a normal round, and a coverage table that states the missing
    guided review as a named gap instead of leaving an empty list that looks
    like a clean corpus.
    """
    from pathlib import Path

    sb = Path(sb)
    rows = list(cold_start_findings_rows(ctx, r) or [])
    if journal_is_scoped(ctx):  # defensive: a scoped round never reaches here
        rows = []
    target = safe_mkdir(sb / GUIDED_REVIEW_DIR)
    safe_mkdir(target / "round2")
    # The gap text and the provenance labels describe what actually ran: a
    # both-reviews-off root has NO review source and must not claim the
    # cold-start review produced its rows (F25/F05).
    cs_off = cold_start_review_of(ctx) == "off"
    gap = BOTH_REVIEWS_OFF_GAP if cs_off else GUIDED_REVIEW_GAP
    write_json_atomic(sb / FINDINGS_REL, _frozen_review_doc(r, gap))
    rows_md = _cold_start_findings_md(rows, level=1)
    if cs_off:
        md_title = "# Frozen finding list — no review source (both reviews off)"
        md_provenance = (
            f"No review ran for this round, so none of the {len(rows)} X-9xx row(s) "
            f"below comes from cold_start_review; the same rows (if any) are in "
            f"`guided_review/round2/findings_extra.json`.")
        discovery_source = "no_review"
        discovery_title = "# Discovery list (no review source)"
    else:
        md_title = "# Frozen finding list — cold-start review only"
        md_provenance = (
            f"The {len(rows)} X-9xx row(s) below are the cold-start review's "
            f"findings (the same rows are in "
            f"`guided_review/round2/findings_extra.json`).")
        discovery_source = "cold_start_review"
        discovery_title = "# Discovery list (cold-start review)"
    write_text_atomic(sb / GUIDED_REVIEW_DIR / "findings.md",
                      f"{md_title}\n\n"
                      f"{gap}\n\n"
                      f"{md_provenance}\n\n"
                      f"{rows_md}\n")
    discovery_json = f"{GUIDED_REVIEW_DIR}/round2/findings_extra.json"
    write_json_atomic(sb / discovery_json,
                      {"findings": rows, "source": discovery_source,
                       "guided_review": "off", "named_gap": gap})
    write_text_atomic(sb / f"{GUIDED_REVIEW_DIR}/round2/findings_extra.md",
                      f"{discovery_title}\n\n" + gap
                      + "\n\n" + rows_md + "\n")
    return {"rows": len(rows), "named_gap": gap}


def frozen_review_is_synthesized(ctx) -> bool:
    """Is the round's frozen review synthesized from the cold-start review?

    True only under `--no-guided-review`: the guided review is not planned, so
    nothing produces `guided_review/findings.json` and `synthesize_frozen_review`
    writes the gap-declaring view instead. A concern-scoped round has its own
    producer (the concerns run) and branches on that BEFORE asking this, so the
    predicate is never true there (`--no-guided-review` is refused with a scoped
    mode at setup).
    """
    if journal_is_scoped(ctx):
        # set-revision-mode can reach a scoped mode while the root still records
        # guided_review=off; the scoped round has no cold-start review either, so
        # there is no synthesized frozen view to write (F264).
        return False
    return not guided_review_enabled(ctx)


def review_producer_rid(ctx, r: int):
    """The run id whose output defines the round's frozen review.

    That is the guided review (session B under `--review-split`, but only for a
    `full`-scope review -- `round_run_plan` plans no B for a formatting-writing
    round) when the policy plans it, and the cold-start review when it does not
    -- the run whose completion gates the frozen view either way. Whether that
    view is COPIED or SYNTHESIZED is `frozen_review_is_synthesized`.
    """
    if not guided_review_enabled(ctx):
        return rid_cold_start_review(r)
    if (review_split_of(ctx) != "off" and not journal_is_scoped(ctx)
            and round_review_scope(ctx, r) == "full"):
        return rid_guided_review_b(r)
    return rid_guided_review(r)
