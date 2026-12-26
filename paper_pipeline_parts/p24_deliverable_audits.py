# -*- coding: utf-8 -*-
# Part 24/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals. Imports and names defined by earlier parts are
# therefore in scope exactly as they were in the single-file source.
from __future__ import annotations

# =====================================================================
# DELIVERABLE AUDITS: the generated concern ledger and the response to
# reviewers are LLM deliverables. Each is checked by an INDEPENDENT audit
# session (read-only, one disposition per element, no new findings) and then
# repaired by ONE separate session that re-validates every row before applying
# it. This is the same producer -> audit -> repair chain the revised manuscript
# already uses (`revision_audit` -> bounded repair), applied to the two journal
# deliverables that had no independent check.
#
# The two scoped modes (`major`/`minor`) admit HUMAN feedback only, so no
# LLM-review row can become a concern or a finding. That is enforced at the
# stream level in p02 (`"streams": ("human",)`) and re-proved here.
#
# These stages are ordinary planned runs (one sandbox each), not auxiliary
# sessions: the concern chain sits between `concerns` and `revise`; the response
# chain sits between `response` and the journal-submission assembly.
# =====================================================================

CONCERN_AUDIT_DIRNAME = "concern_audit"
CONCERN_AUDIT_JSON_REL = "concern_audit/CONCERN_AUDIT.json"
CONCERN_AUDIT_MD_REL = "concern_audit/CONCERN_AUDIT.md"
CONCERN_AUDIT_UNRESOLVED_REL = "concern_audit/UNRESOLVED.md"
CONCERN_AUDIT_COVERAGE_REL = "concern_audit/coverage.md"

CONCERN_REPAIR_DIRNAME = "concern_repair"
CONCERN_REPAIR_LEDGER_REL = "concern_repair/REPAIR_LEDGER.json"
CONCERN_REPAIR_LOG_REL = "concern_repair/REPAIR_LOG.md"

RESPONSE_AUDIT_DIRNAME = "response_audit"
RESPONSE_AUDIT_JSON_REL = "response_audit/RESPONSE_AUDIT.json"
RESPONSE_AUDIT_MD_REL = "response_audit/RESPONSE_AUDIT.md"
RESPONSE_AUDIT_UNRESOLVED_REL = "response_audit/UNRESOLVED.md"
RESPONSE_AUDIT_COVERAGE_REL = "response_audit/coverage.md"

RESPONSE_REPAIR_DIRNAME = "response_repair"
RESPONSE_REPAIR_LEDGER_REL = "response_repair/REPAIR_LEDGER.json"
RESPONSE_REPAIR_LOG_REL = "response_repair/REPAIR_LOG.md"

CONCERN_AUDIT_VERDICTS = ("confirmed", "defective", "dropped")
CONCERN_DEFECT_TYPES = ("not-human", "not-a-demand", "duplicate", "wrong-source",
                        "wrong-author", "wrong-quote", "wrong-disposition",
                        "wrong-location", "wrong-action", "wrong-summary",
                        "wrong-evidence", "other")
RESPONSE_DEFECT_TYPES = ("missing-answer", "unsupported-claim", "wrong-citation",
                         "non-verbatim-quote", "wrong-status", "overclaim",
                         "underclaim", "inconsistent-map", "non-human-concern",
                         "other")
REPAIR_VERDICTS = ("confirmed", "rejected")
REPAIR_ACTIONS = ("kept", "corrected", "merged", "dropped", "no-change")


def _deliverable_audit_policy(ctx, key: str) -> str:
    """`on` unless the ROOT'S CONFIG turned it off.

    The gate is mandatory (rule 1C): the operator's recorded setup choice is the
    only switch -- `--concerns-audit off` / `--response-audit off`, which setup
    writes into `pipeline_config.json` (rule 1 requires the skip to be
    recorded). The environment used to override it here, which let
    `PAPER_CONCERN_AUDIT=off` disable a mandatory audit while the recorded
    config still said `on`: a silent zero for a class the rules require to be
    covered, and exactly the kind of opt-out rule 1 says the pipeline ignores.

    An absent or JSON-null config value means the default `on`; only an explicit
    off/0/no/false/none spelling disables the gate (F091).
    """
    off = {"off", "0", "no", "false", "none"}
    cfg = getattr(ctx, "cfg", None) or {}
    if key not in cfg:
        return "on"
    value = cfg.get(key)
    if value is None:
        return "on"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, (int, float)):
        return "on" if value else "off"
    raw = str(value).strip().lower()
    return "off" if raw in off else "on"


def concern_audit_of(ctx) -> str:
    """The concern-audit/repair chain policy (major/minor only)."""
    return _deliverable_audit_policy(ctx, "concern_audit")


def response_audit_of(ctx) -> str:
    """The response-audit/repair chain policy (every mode with a response)."""
    return _deliverable_audit_policy(ctx, "response_audit")


def deliverable_audit_gaps(ctx) -> list:
    """Named gaps for each deliverable audit the operator switched OFF (rule 1).

    `--concerns-audit off` / `--response-audit off` are recorded setup choices,
    but a decision derived from that root may not look audited when it is not:
    the skip travels with the decision as a named gap, exactly like the
    revision-audit opt-out (rule 10: a verdict may not claim more than it has).
    """
    gaps = []
    if journal_is_scoped(ctx) and concern_audit_of(ctx) == "off":
        gaps.append("the concern ledger was not independently audited "
                    "(--concerns-audit off): the scoped revision consumed an unaudited ledger")
    if journal_needs_response(ctx) and response_audit_of(ctx) == "off":
        gaps.append("the response letter was not independently audited "
                    "(--response-audit off or its recorded policy)")
    if champion_audit_of(ctx) == "off":
        gaps.append("the champion audit/repair was disabled at setup "
                    "(--champion-audit off): the selected champion was not audited")
    if not audit_enabled(ctx):
        gaps.append("review-finding filtering was disabled at setup "
                    "(--review-finding-filtering off): frozen review findings were not "
                    "independently disposed")
    for _key, _flag, _what in (
            ("config_audit", "--config-fill-audit", "the setup config-fill writer"),
            ("add_venue_audit", "--add-venue-audit", "the venue-profile writer"),
            ("template_audit", "--conform-audit", "the template-first writer"),
            ("response_writer_audit", "--response-self-audit",
             "the response writer internal self audit"),
            ("response_draft_audit", "--response-draft-audit", "the response-draft writer"),
            ("feedback_audit", "--feedback-audit", "the feedback concern-ledger writer"),
            ("rewrite_audit", "--rewrite-audit", "the rewrite candidates"),
            ("integrate_audit", "--integrate-audit", "the integrated candidates")):
        if write_audit_policy(ctx, None, _key) == "off":
            gaps.append(f"{_what} audit/repair was disabled at setup ({_flag} off)")
    return gaps


def _triage_reason_ok(text, min_words: int = 4) -> bool:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(re.findall(r"\S+", t)) < int(min_words):
        return False
    try:
        if _reason_is_generic_filler(t):
            return False
    except Exception:                                            # noqa: BLE001
        pass
    return True


def _concern_source_rid(ctx: Ctx, r: int) -> str:
    """The run id that carries this root's concern ledger.

    Major/minor use the CONCERN-REPAIRED ledger when that stage ran; otherwise
    the generated ledger. Every other feedback mode uses the FEEDBACK ledger.
    """
    if journal_is_scoped(ctx):
        _rep = ctx.run(rid_concern_repair(r))
        if _rep is not None and _rep.get("status") == "done":
            return rid_concern_repair(r)
        if _rep is not None and concern_audit_of(ctx) == "on":
            # An EXISTING failed/pending repair is mandatory when the policy is
            # on: it must BLOCK the downstream stage instead of silently
            # falling back to the unaudited generated ledger (F018). A MISSING
            # run keeps the legacy fallback (a pre-concern-audit root/fixture
            # never planned one).
            return rid_concern_repair(r)
        return rid_concerns(r)
    return rid_feedback(r)


def _journal_concern_source(ctx: Ctx, r: int) -> Path:
    """The sandbox that carries the concern ledger for this round."""
    rid = _concern_source_rid(ctx, r)
    _require_done(ctx, rid, "the concern ledger is the input of this stage")
    return ctx.sandbox_of(ctx.run(rid))


def response_comment_verifies(ctx, sb: Path, row, comment: str, concern_quote: str) -> bool:
    """The letter's Comment must be the ledger quote AND verbatim human text.

    A shorter excerpt of the verified quote is allowed. A LONGER human quote is
    allowed only for a human-only concern, and only when the whole comment is
    verbatim in the human text and still contains the concern's quote: that
    cannot smuggle in invented reviewer words. For an LLM-containing row the
    strict (comment-within-quote) rule stands.
    """
    if response_comment_is_verbatim(comment, concern_quote):
        return response_comment_human_verbatim(ctx, sb, row, comment)
    if _concern_names_llm(sb, row):
        return False
    q = " ".join(str(concern_quote or "").split())
    c = " ".join(str(comment or "").split())
    return bool(q and c and _human_boundary_contains(c, q)
                and response_comment_human_verbatim(ctx, sb, row, comment))


def _human_boundary_contains(hay: str, needle: str) -> bool:
    """A case- and punctuation-sensitive span on word boundaries."""
    if not needle:
        return False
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


def _concern_names_llm(sb: Path, row) -> bool:
    llm_dir = sb / "feedback" / "llm" / "files"
    llm_names = ([p.name for p in sorted(llm_dir.iterdir())
                  if p.is_file() and not p.is_symlink()] if llm_dir.is_dir() else [])
    human_names = _staged_human_names(sb)
    srcs = [t.strip() for t in re.split(r"\s*;\s*|\s+\+\s+",
                                          str((row or {}).get("source") or ""))
            if t.strip()]
    llm_exact = {str(n).lower() for n in llm_names}
    for tok in srcs:
        if not _name_matches(tok, llm_names):
            continue
        # A bare basename/stem that also names a staged HUMAN file is
        # ambiguous, not evidence of an LLM row: the flattened variant set
        # reduced `human__editor.txt` and `llm__editor.txt` to the same
        # `editor.txt`, so a human row bypassed the human-verbatim gate (F41).
        # Only a stream-qualified spelling or the exact staged LLM name closes
        # the row as LLM-containing.
        low = tok.lower()
        if _name_matches(tok, human_names) and not (
                low in llm_exact
                or low.startswith(("llm/", "llm_", "llm-"))
                or low.startswith(LLM_FEEDBACK_DIR.lower() + "/")):
            continue
        return True
    return False


def response_comment_human_verbatim(ctx, sb: Path, row, comment: str) -> bool:
    """Is the letter's Comment a verbatim span of the HUMAN feedback?

    The ledger quote is already verified, but the LETTER is the deliverable a
    reviewer reads: the quotation must preserve the reviewer's own typo, wrong
    punctuation and capitalization rather than a cleaned-up version. Only human
    feedback files are searched; an LLM-only concern (unscoped modes) has no
    human text to bind and the ledger's own quote check stands.
    """
    tdir = sb / "feedback" / "text"
    if not tdir.is_dir():
        # Fail CLOSED when human feedback exists but its text conversion does.
        # Returning True unconditionally let a response letter quote invented
        # reviewer words whenever the converted tree was missing (only an
        # LLM-only concern has no human text to bind).
        files_dir = sb / "feedback" / "files"
        human_present = files_dir.is_dir() and any(
            p.is_file() and not p.is_symlink() for p in files_dir.iterdir())
        if human_present and not _concern_names_llm(sb, row):
            return False
        return True
    human_names = _staged_human_names(sb)
    # A converted text file is `<staged>.txt` (and older roots have only
    # feedback/text/): include those spellings when binding a concern's source,
    # or `editor.txt.txt` looked like no staged file at all and the check was
    # skipped (F007).
    for p in sorted(tdir.glob("*.txt")):
        name = p.name
        human_names.append(name[:-4] if name.lower().endswith(".txt") else name)
        human_names.append(name)
    human_names = sorted(set(human_names))
    srcs = [t.strip() for t in re.split(r"\s*;\s*|\s+\+\s+",
                                          str((row or {}).get("source") or ""))
            if t.strip()]
    # A concern that names ANY LLM-review file is not a human-only row (the
    # ledger's own quote check governs it); do not demand its text in the human
    # stream. Otherwise the row must name a staged human file, and the comment
    # must occur verbatim in the human text.
    if _concern_names_llm(sb, row):
        return True
    if srcs and not any(_name_matches(tok, human_names) for tok in srcs):
        # A human row that names a file none of the staged human sources match
        # cannot be verified: fail closed instead of accepting it unbound (F007).
        return False
    c_norm = " ".join(str(comment or "").split())
    if not c_norm:
        return False
    for p in sorted(tdir.glob("*.txt")):
        text = read_text_bounded(p)
        if text is None:
            continue
        if _human_boundary_contains(" ".join(text.split()), c_norm):
            return True
    return False


def _concern_ids(sb: Path) -> list:
    return [str(r.get("id") or "") for r in journal_concern_rows(sb)
            if str(r.get("id") or "")]


def _rows_by_id(rows) -> dict:
    # `(rows or [])` iterated a scalar (`"rows": 5`) and raised TypeError out of
    # every postcheck that re-read an agent-written artifact (F29).
    if not isinstance(rows, list):
        return {}
    return {str(r.get("id") or ""): r for r in rows if isinstance(r, dict)}


def _defect_rows(value) -> list:
    """The audit row's `defects` as a list of objects.

    A scalar member (`"defects": 5`) was iterated directly and raised
    TypeError out of both repair validators (F27); a malformed member is
    simply no usable defect row.
    """
    if not isinstance(value, list):
        return []
    return [d for d in value if isinstance(d, dict)]


def _staged_human_names(sb: Path) -> list:
    """The regular human feedback files staged under feedback/files/."""
    d = sb / "feedback" / "files"
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.iterdir()):
        try:
            if p.is_file() and not p.is_symlink():
                out.append(p.name)
        except OSError:
            continue
    return out


def _name_matches(cell: str, names) -> bool:
    """Does a ledger/coverage spelling name one of these staged files?

    The staged name is the corpus LABEL with `/` flattened to `__`
    (`human-review-feedback/editor.txt` -> `human-review-feedback__editor.txt`),
    while a ledger may cite the corpus label, its basename or the staged name.
    Matching the flattened tail is what makes the human/LLM stream resolution
    and the coverage gate work on real roots, not only on flat fixtures.
    """
    low = str(cell or "").strip().lower()
    if not low:
        return False
    # A staged LLM review is often cited with the stream prefix
    # (`llm_review.md` for staged `review.md`): match the bare name too.
    lows = {low}
    for pref in ("llm_", "llm-", "llm/"):
        if low.startswith(pref) and len(low) > len(pref):
            lows.add(low[len(pref):])
    for name in names:
        n = str(name).lower()
        variants = {n}
        if "/" in n:
            variants.add(n.rsplit("/", 1)[-1])
        if "." in n:
            variants.add(n.rsplit(".", 1)[0])
            if "/" in n:
                variants.add(n.rsplit("/", 1)[-1].rsplit(".", 1)[0])
        if "__" in n:
            base = n.rsplit("__", 1)[-1]
            variants.add(base)
            variants.add(base + ".txt")
            if "." in base:
                variants.add(base.rsplit(".", 1)[0])
        variants.add(n + ".txt")
        if any(l == v or l.endswith("/" + v) for l in lows for v in variants if v):
            return True
    return False


def _coverage_name_matches(cell, staged_name) -> bool:
    """A coverage cell must name THIS staged file, not just a shared basename.

    The staged name is `<area>__<file>`; a ledger may cite the flattened name,
    the corpus label (`<area>/<file>`) or the bare basename. An unrelated path
    ending in the same basename (`area/other/editor.txt`) is not a match.
    """
    low = str(cell or "").strip().lower().replace("\\", "/")
    name = str(staged_name or "").strip().lower()
    if not low or not name:
        return False
    variants = {name, name.replace("__", "/"), name.rsplit("/", 1)[-1]}
    if "__" in name:
        variants.add(name.rsplit("__", 1)[-1])
    # The concern-audit prompt's own schema spells the staged file as
    # `feedback/files/<name>`; normalise that prefix before matching (F111).
    variants |= {f"feedback/files/{v}" for v in list(variants) if v}
    return low in variants


def _list_member(data, key: str, rel: str) -> tuple:
    """(list, error) for a validator's collection member.

    `(data.get(key) or [])` raised `TypeError: 'int' object is not iterable`
    when an agent wrote `"rows": 5`, so a malformed artifact crashed the
    postcheck instead of being reported and retried (F48).
    """
    raw = data.get(key) if isinstance(data, dict) else None
    if raw is None:
        return [], None
    if not isinstance(raw, list):
        return [], (f"{rel}: `{key}` must be a list of row objects "
                    f"(got {type(raw).__name__})")
    return raw, None


def _coverage_problems(rows, required_files, rel: str) -> list:
    """Every staged human feedback file needs its own examined row."""
    errs = []
    _rows, _bad = _list_member({"coverage": rows}, "coverage", rel)
    if _bad:
        return [_bad]
    coverage = [r for r in _rows if isinstance(r, dict)]
    if not coverage:
        return [f"{rel}: the audit carries no coverage rows; one row per human "
                f"feedback file is required"]
    for name in required_files:
        hits = [r for r in coverage
                if _coverage_name_matches(r.get("file") or r.get("area") or "", name)]
        if not hits:
            errs.append(f"{rel}: no coverage row names the staged human feedback file "
                        f"{name!r}")
        elif len(hits) > 1:
            errs.append(f"{rel}: {len(hits)} coverage rows name the same staged file "
                        f"{name!r}; cite each file once")
    for r in coverage if required_files else []:
        cell = r.get("file") or r.get("area") or ""
        matched = [n for n in required_files if _coverage_name_matches(cell, n)]
        if len(matched) > 1:
            errs.append(f"{rel}: coverage row {str(cell)!r} matches "
                        f"{len(matched)} staged files "
                        f"({', '.join(sorted(matched))}); cite the full staged name")
        elif not matched:
            # The prompt invites extra rows for "any source file you checked";
            # only a cell that names no file at all is an error (F111).
            if not re.search(r"[./]", str(cell)):
                errs.append(f"{rel}: coverage row {str(cell)!r} does not name a staged "
                            f"human feedback file")
    for r in coverage:
        examined = r.get("examined")
        if (isinstance(examined, str) and examined.strip().isascii()
                and examined.strip().isdecimal()):
            # Bound the digit count before int(): a 5000-digit string passes
            # isdigit and raises ValueError beyond CPython's conversion limit,
            # aborting the postcheck instead of reporting a malformed row.
            digits = examined.strip()
            examined = (int(digits) if len(digits) <= 18
                        else f"<{len(digits)}-digit integer>")
        # `bool` is a subclass of `int`: `examined: true/false` used to pass as
        # 1/0 and certify a malformed coverage row (F094).
        if isinstance(examined, bool) or not isinstance(examined, int) or examined < 1:
            errs.append(f"{rel}: a coverage row's `examined` must be a positive "
                        f"integer (got {examined!r}); a file the audit claims to "
                        f"cover was examined at least once")
        if not _defect_basis_ok(r.get("note")):
            errs.append(f"{rel}: a coverage row carries no usable `note` (say what was "
                        f"checked, not `x`)")
    return errs


_WEAK_DEFECT_BASIS_RE = re.compile(
    r"(?i)^(?:see\s+(?:the\s+)?(?:above|below|here|there|prior|previous|report|"
    r"details?|file|source|sheet|document|artifact|paper)|"
    r"see\s+attached|"
    r"it\s+is\s+obvious|"
    r"as\s+(?:discussed|above|before|noted|stated)|ditto|ibid(?:\.|em)?|"
    r"the\s+(?:text|paper|document|file|source|data|letter|response|map|ledger|"
    r"table|section|author|rule|reviewer|editor)\s+(?:says?(?:\s+so)?|said(?:\s+so)?)|"
    r"it\s+says?\s+so|"
    r"trust\s+me|believe\s+me|"
    r"(?:some|any)\s+words?\s+(?:here|there))[.!]?$")


def _defect_basis_ok(basis) -> bool:
    """Is a concern/response defect `basis` re-runnable, not a rubber stamp?

    The old check accepted any non-empty string, so `x`, `ok`, `see above` and
    `the text says so` discharged an independent audit with no evidence. A real
    basis names a file/line/quote, a re-runnable check, or at least two content
    words in prose; a bare path (`target/x`) is also evidence even though it
    yields one content token.
    """
    text = " ".join(str(basis or "").split()).strip()
    if len(re.sub(r"[^A-Za-z0-9]", "", text)) < 3:
        return False
    try:
        if _reason_is_generic_filler(text):
            return False
    except Exception:                                            # noqa: BLE001
        pass
    if _WEAK_DEFECT_BASIS_RE.match(text):
        return False
    if _defect_triage_reason_ok(text):
        return True
    return bool(re.search(r"[\w.-]+/[\w./-]+|:\d+\b|`[^`\n]+`|"
                          r"[\"'][^\"'\n]{3,}[\"']", text))


def _defect_problems(defects, allowed, rel: str, cid: str,
                     correction_required: bool) -> list:
    errs = []
    rows = [d for d in (defects or []) if isinstance(d, dict)]
    if not rows:
        return [f"{rel}: concern {cid}: a defect verdict needs at least one `defects` row"]
    for i, d in enumerate(rows, 1):
        typ = str(d.get("type") or "").strip()
        if typ not in allowed:
            errs.append(f"{rel}: concern {cid} defect {i}: type {typ!r} is not one of "
                        f"{', '.join(allowed)}")
            continue
        if not _defect_basis_ok(d.get("basis")):
            errs.append(f"{rel}: concern {cid} defect {i}: `basis` is empty/filler "
                        f"(give the file/line/quote a different session can re-run)")
        if typ in ("duplicate",):
            if not str(d.get("correct") or "").strip():
                errs.append(f"{rel}: concern {cid} defect {i}: a duplicate needs the "
                            f"surviving concern id in `correct`")
        elif typ in ("not-human", "not-a-demand"):
            # A drop has no replacement value; the evidence is the basis.
            pass
        elif correction_required:
            if not str(d.get("wrong") or "").strip():
                errs.append(f"{rel}: concern {cid} defect {i}: `wrong` is empty (quote "
                            f"the exact current value)")
            if not str(d.get("correct") or "").strip():
                errs.append(f"{rel}: concern {cid} defect {i}: `correct` is empty (the "
                            f"exact replacement the repair applies)")
            if str(d.get("wrong") or "").strip() == str(d.get("correct") or "").strip():
                # A defect that maps a value to ITSELF describes no change, so
                # the repair binding below cannot bind it (F112).
                errs.append(f"{rel}: concern {cid} defect {i}: `wrong` and `correct` "
                            f"are identical; a defect must describe a change")
    return errs


# ---------------------------------------------------------------------
# CONCERN AUDIT
# ---------------------------------------------------------------------

def concern_audit_prompt(ctx: Ctx, sb: Path, r: int, execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    ids = _concern_ids(sb)
    return page_stage_prompt(sb, f"""CONCERN AUDIT — independent check of the generated concern ledger
(round {int(r)}; read-only. You did NOT write this ledger.)

Your sandbox:
  base/                    the manuscript the feedback is about (read-only)
  non-revised/             the pristine original (read-only)
  concerns/                the generated ledger JF_concerns.json|md + SEED_COVERAGE.md
                           (READ-ONLY: this is the artifact you audit)
  guided_review/findings.json  the JF finding list derived from that ledger (READ-ONLY)
  feedback/files/          the ORIGINAL human feedback files (read-only)
  feedback/text/           the same files as plain text; quote from THIS
  feedback/original_submission/  the reviewer-visible earlier manuscript, when present
                           (EVIDENCE only)
  concern_audit/           YOUR OUTPUT DIR

A concern-scoped (major/minor) revision may answer ONLY what a HUMAN reviewer
raised. The LLM review is not a concern source in this mode and is not staged.
Every ledger row's quote was already checked mechanically for verbatim
occurrence; your job is the part a mechanical check cannot do: is the quoted
span actually a HUMAN reviewer's demand, and are the row's attribution,
disposition, location and finding mapping right?

TASK — dispose EVERY concern id, exactly once, and generate NO new concern:
{', '.join(ids) if ids else '(the ledger lists no concerns)'}

For each id choose one verdict:
  * `confirmed`  — no defect: the concern is a human reviewer's demand, the quote
    is a VERBATIM human text span (typos, wrong punctuation and capitalization
    preserved — never corrected), the author/source are supported, the
    disposition is defensible, and the JF finding (if any) is correct.
  * `defective`  — the concern IS human-raised, but one or more fields need
    correction. List one `defects` row per defect, with the exact current value
    (`wrong`), the exact replacement (`correct`) and the basis.
  * `dropped`    — the row is not a human reviewer's demand. A `dropped` row also
    carries at least one `defects` row explaining why.

Defect types:
  not-human          — the quote/source is not a human feedback file (should not
                       occur in this mode; record it if it does)
  not-a-demand       — the quote is verbatim but is background, thanks, a
                       previous-response promise, or otherwise not a reviewer demand
  duplicate          — the same demand as another row; `correct` is the surviving id
  wrong-source       — the source cell names the wrong human file
  wrong-quote        — the quote was cleaned up or altered (typo/punctuation/
                       capitalization changed); `correct` is the exact human span
  wrong-author       — the reviewer/editor attribution is not supported
  wrong-disposition  — to-fix / already-addressed / manual / not-applicable is wrong
  wrong-location     — the base/ location does not carry the concern, or is only
                       in original_submission/
  wrong-action       — text / analysis / new-experiment / clarification / formatting /
                       policy / disagree is wrong
  wrong-summary      — the summary misstates the demand
  wrong-evidence     — evidence_needed is missing or wrong
  other              — say exactly what

`already-addressed` must name a base/ location that actually answers the concern.
`not-applicable` must give a real rationale. `manual` must be a real author action.
`to-fix` must have a location in the CURRENT base/. A concern that only exists in
feedback/original_submission/ is already-addressed or not-applicable, never to-fix.

A DEFECT YOU NOTICE OUTSIDE THE LEDGER (a manuscript problem, a non-human item,
a broken quote you cannot correct, an evidence file you cannot read) goes to
`concern_audit/UNRESOLVED.md` as ONE line with its location and re-runnable
evidence. It is NOT a finding, NOT a new concern, and the repair will not act on
it. Do not add an `AU-*`/`CA-*` row.

WRITE:
  * concern_audit/CONCERN_AUDIT.json — exactly:
    {{"round": {int(r)},
      "rows": [{{"id": "R1-1",
                 "verdict": "confirmed|defective|dropped",
                 "defects": [{{"type": "<above>", "wrong": "...", "correct": "...",
                               "basis": "<file:line, verbatim quote, or re-runnable check>"}}],
                 "reason": "<<= 60 words>",
                 "evidence": "<<= 40 words: what you re-read or re-ran>"}}],
      "coverage": [{{"file": "<feedback/files/...>", "examined": 1, "defects": 0,
                     "note": "what you checked"}}],
      "notes": "..."}}
    ONE row per ledger id, no extras, no duplicates.
  * concern_audit/CONCERN_AUDIT.md — the same, human-readable.
  * concern_audit/coverage.md — one coverage row per staged human feedback file
    (use the file's staged name) plus what you could not check.
  * concern_audit/UNRESOLVED.md — observations (write "none" when there are none).

Do NOT edit base/, non-revised/, concerns/, guided_review/ or feedback/. Do NOT
write a repaired ledger, a finding list or a response letter here.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "concern_audit", run_id "{sb.name}",
round {int(r)}, status "complete", confirmed N, defective N, dropped N) as the
very LAST step, AFTER the pre-flight below.
{selfcheck_block("concern_audit", sb.name, int(r), sb)}
""", [], "concern_audit", execution_profile)


def materialize_concern_audit(ctx: Ctx, r: int) -> dict:
    rid = rid_concern_audit(r)
    con_rec = _require_done(ctx, rid_concerns(r),
                            "the concern audit consumes the generated concern ledger")
    a1 = ctx.run(rid_a1(r))
    if a1 is None or a1.get("status") != "done":
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} is not done")
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    src = ctx.sandbox_of(con_rec)
    ensure_copy(src / "concerns", sb / "concerns")
    ensure_copy(src / GUIDED_REVIEW_DIR, sb / GUIDED_REVIEW_DIR)
    if (src / "feedback").is_dir():
        ensure_copy(src / "feedback", sb / "feedback")
    safe_mkdir(sb / CONCERN_AUDIT_DIRNAME)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              with_prior_failure(
                                  concern_audit_prompt(
                                      ctx, sb, r,
                                      execution_profile=execution_profile_of(ctx)), note)
                              + shared_blocks()))
    rec = ctx.register(rid, "concern_audit", r, f"runs/{rid}",
                       upstream_run_id=rid_concerns(r))
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base",
                                                    on_error="<unreadable>"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR,
                                                          follow_dir_links=True,
                                                          on_error="<unreadable>"),
                              "concerns": hash_manifest(sb / "concerns",
                                                        on_error="<unreadable>"),
                              "guided_review": hash_manifest(sb / GUIDED_REVIEW_DIR,
                                                             on_error="<unreadable>")}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True,
                                                          on_error="<unreadable>")
    return rec


def _concern_location_ids(rows, sb: Path = None) -> set:
    """Ids whose to-fix/already-addressed location is not a file in `base/`."""
    out = set()
    base = None
    if sb is not None:
        try:
            base = (Path(sb) / "base").resolve()
        except (OSError, RuntimeError):
            base = None
    for row in (rows or []):
        if not isinstance(row, dict):
            continue
        disp = str(row.get("disposition") or "")
        if disp not in ("to-fix", "already-addressed"):
            continue
        loc = str(row.get("manuscript_location") or "")
        if re.search(r"(?i)(?:^|/)original_submission/", loc):
            out.add(str(row.get("id") or ""))
            continue
        if disp == "to-fix" and not loc.strip():
            # The prompt requires every to-fix row to name a location in the
            # CURRENT base/; an empty one used to be skipped by this audit, so
            # the only enforcement of that requirement was never reported.
            out.add(str(row.get("id") or ""))
            continue
        if base is None or not base.is_dir() or not loc.strip():
            continue
        # Strip a `:line`/`:start-end` suffix, then require a path-like token
        # that resolves to a REGULAR file inside this sandbox's base/. A prose
        # location ("Table 1", "Methods P3") is not a path and is not checked.
        raw = re.sub(r":\d+(?:-\d+)?\s*$", "", loc.strip()).strip()
        if raw.startswith("base/"):
            raw = raw[5:]
        if not raw or "://" in raw or not re.search(r"[./\\]", raw):
            continue
        try:
            target = (base / raw).resolve()
            target.relative_to(base)
        except (OSError, RuntimeError, ValueError):
            out.add(str(row.get("id") or ""))
            continue
        if not target.is_file():
            out.add(str(row.get("id") or ""))
    return out


def _concern_location_problems(rows, sb: Path = None) -> list:
    """A to-fix/already-addressed location must live in the CURRENT base."""
    return [f"concern {cid!r}: a to-fix/already-addressed location does not resolve to "
            f"a regular file inside the current base/ (it names evidence such as "
            f"feedback/original_submission/, escapes base/, or does not exist)"
            for cid in sorted(_concern_location_ids(rows, sb))]


def concern_audit_artifact_problems(audit, concern_ids, sb: Path) -> list:
    errs = []
    if not isinstance(audit, dict):
        return [f"{CONCERN_AUDIT_JSON_REL} does not parse as a JSON object"]
    _rows, _bad = _list_member(audit, "rows", CONCERN_AUDIT_JSON_REL)
    if _bad:
        return [_bad]
    rows = [r for r in _rows if isinstance(r, dict)]
    if not rows:
        return [f"{CONCERN_AUDIT_JSON_REL} carries no disposition rows; one row per concern "
                f"id is required (silence is not allowed)"]
    want = [str(x) for x in concern_ids]
    got = [str(r.get("id") or "") for r in rows]
    dups = sorted({x for x in got if x and got.count(x) > 1})
    if dups:
        errs.append(f"{CONCERN_AUDIT_JSON_REL}: concern id(s) appear more than once: "
                    f"{', '.join(dups[:6])}")
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        errs.append(f"{CONCERN_AUDIT_JSON_REL} does not dispose {len(missing)} concern(s): "
                    f"{', '.join(missing[:6])}")
    if extra:
        errs.append(f"{CONCERN_AUDIT_JSON_REL} names {len(extra)} row(s) that are not ledger "
                    f"concerns: {', '.join(extra[:6])} (the audit generates no new concern)")
    for row in rows:
        cid = str(row.get("id") or "")
        verdict = str(row.get("verdict") or "").strip()
        if verdict not in CONCERN_AUDIT_VERDICTS:
            errs.append(f"concern {cid}: verdict {verdict!r} must be one of "
                        f"{', '.join(CONCERN_AUDIT_VERDICTS)}")
            continue
        if not _triage_reason_ok(row.get("reason")):
            errs.append(f"concern {cid}: `reason` is empty/filler; name the evidence checked")
        if not _defect_basis_ok(row.get("evidence")):
            errs.append(f"concern {cid}: `evidence` is empty or a rubber stamp; name a "
                        f"location, verbatim quote or re-runnable check")
        _raw_defects = row.get("defects")
        defects = [d for d in (_raw_defects if isinstance(_raw_defects, list) else [])
                   if isinstance(d, dict)]
        _types = {str(d.get("type") or "").strip() for d in defects}
        if verdict == "dropped":
            _bad = _types - {"not-human", "not-a-demand"}
            if _bad:
                errs.append(f"concern {cid}: a dropped concern may only be dropped for "
                            f"not-human/not-a-demand, not "
                            f"{', '.join(sorted(_bad))} (a human-raised field defect is "
                            f"`defective`, not `dropped`)")
        if verdict == "defective" and (_types & {"not-human", "not-a-demand"}):
            errs.append(f"concern {cid}: a 'defective' concern must be human-raised; use "
                        f"'dropped' for not-human/not-a-demand")
        if verdict == "confirmed" and defects:
            errs.append(f"concern {cid}: verdict 'confirmed' must carry no defects")
        elif verdict in ("defective", "dropped"):
            errs.extend(_defect_problems(
                defects, CONCERN_DEFECT_TYPES, CONCERN_AUDIT_JSON_REL, cid,
                correction_required=(verdict == "defective")))
        if verdict == "dropped":
            # A dropped row must name why it is not a human demand; the defect
            # list is mandatory above, and a bare "duplicate" needs its target.
            pass
    errs.extend(_coverage_problems(audit.get("coverage"), _staged_human_names(sb),
                                   CONCERN_AUDIT_JSON_REL))
    return errs


def postcheck_concern_audit(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "concern_audit", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    errs.extend(original_submission_staging_problems(ctx, sb))
    # The frozen ledger is the object under audit: its own contract must hold
    # before a disposition can mean anything (verbatim quote, seed coverage,
    # human-only source, schema).
    data = journal_ledger_problems(ctx, sb, errs, warns, require_seed=True)
    ids = [str(x.get("id")) for x in (data.get("concerns") or [])
           if isinstance(x, dict) and str(x.get("id") or "")]
    aj = sb / CONCERN_AUDIT_JSON_REL
    if not aj.is_file():
        errs.append(f"{CONCERN_AUDIT_JSON_REL} is missing: the audit's dispositions are the "
                    f"deliverable the repair consumes")
    else:
        audit = read_json(aj, revive=False, lenient=True)
        problems = concern_audit_artifact_problems(audit, ids, sb)
        if isinstance(audit, dict):
            _by_id = _rows_by_id(data.get("concerns"))
            _unverified = set(data.get("unverified_authors") or [])
            _bad_loc = _concern_location_ids(data.get("concerns"), sb)
            for _r in _list_member(audit, "rows", CONCERN_AUDIT_JSON_REL)[0]:
                if not isinstance(_r, dict):
                    continue
                _cid = str(_r.get("id") or "")
                _verdict = str(_r.get("verdict") or "").strip()
                if _verdict not in ("confirmed", "defective", "dropped"):
                    continue
                _row = _by_id.get(_cid) or {}
                _raw_defects = _r.get("defects")
                _types = {str(d.get("type") or "").strip()
                          for d in (_raw_defects if isinstance(_raw_defects, list) else [])
                          if isinstance(d, dict)}
                _author_bad = (not str(_row.get("author") or "").strip()
                               or _cid in _unverified)
                if _verdict == "confirmed" and _author_bad:
                    problems.append(f"concern {_cid}: the audit confirmed a row whose "
                                    f"`author` is empty/unsupported; dispose the attribution")
                if _verdict == "defective" and _author_bad and "wrong-author" not in _types:
                    problems.append(f"concern {_cid}: the frozen author is empty/unsupported; "
                                    f"a defective disposition must carry a `wrong-author` "
                                    f"defect (the repair cannot fix an un-audited field)")
                if _verdict == "confirmed" and _cid in _bad_loc:
                    problems.append(f"concern {_cid}: the audit confirmed a to-fix/"
                                    f"already-addressed location that names "
                                    f"feedback/original_submission/; dispose it")
                if _verdict == "defective" and _cid in _bad_loc \
                        and "wrong-location" not in _types:
                    problems.append(f"concern {_cid}: the frozen location names "
                                    f"feedback/original_submission/; a defective disposition "
                                    f"must carry a `wrong-location` defect (the repair cannot "
                                    f"fix an un-audited field)")
        errs.extend(problems)
        if not problems and isinstance(audit, dict):
            rows = [r for r in (audit.get("rows") or []) if isinstance(r, dict)]
            rec["concern_audit"] = {
                "rows": len(rows),
                "confirmed": sum(1 for r in rows
                                 if str(r.get("verdict") or "").strip() == "confirmed"),
                "defective": sum(1 for r in rows
                                 if str(r.get("verdict") or "").strip() == "defective"),
                "dropped": sum(1 for r in rows
                               if str(r.get("verdict") or "").strip() == "dropped"),
            }
            if rec["concern_audit"]["dropped"]:
                warns.append(f"the concern audit dropped {rec['concern_audit']['dropped']} "
                             f"generated concern(s); the repair will remove them unless it "
                             f"independently rejects the drop")
            elif not rec["concern_audit"]["defective"]:
                announce_no_repairable_rows(
                    rec, "concern audit found 0 defective and 0 dropped rows; the concern "
                         "repair has nothing to change (no-op)")
    if not (sb / CONCERN_AUDIT_MD_REL).is_file():
        warns.append(f"{CONCERN_AUDIT_MD_REL} (the human-readable disposition record) is "
                     f"missing")
    unresolved = sb / CONCERN_AUDIT_UNRESOLVED_REL
    if unresolved.is_symlink() or (unresolved.exists() and not unresolved.is_file()):
        errs.append(f"{CONCERN_AUDIT_UNRESOLVED_REL} is a symlink or not a regular file")
    elif not unresolved.is_file():
        errs.append(f"{CONCERN_AUDIT_UNRESOLVED_REL} is missing (write 'none' when there "
                    f"are no observations)")
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# ---------------------------------------------------------------------
# CONCERN REPAIR
# ---------------------------------------------------------------------

def concern_repair_prompt(ctx: Ctx, sb: Path, r: int, execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    ids = _concern_ids(sb)
    return page_stage_prompt(sb, write_pre_verification_block("concern_repair") + "\n"
                            + f"""CONCERN REPAIR — apply the independent concern audit (one pass,
round {int(r)}; you do NOT revise the manuscript)

Your sandbox:
  base/                    the manuscript the concerns are about (read-only)
  non-revised/             the pristine original (read-only)
  concerns/                the generated ledger (EDITABLE OUTPUT)
  guided_review/           the JF finding list + artifacts (EDITABLE OUTPUT)
  feedback/                the human feedback files + text (read-only)
  concern_audit/           the audit's CONCERN_AUDIT.json + evidence (READ-ONLY)
  concern_repair/          YOUR OUTPUT DIR

You are a FINDING-CONSUMING session: the audit's rows are your inputs, never a
substitute for re-verification (rule 1B). For EVERY audit row, re-open the named
concern, the quoted location and the human feedback, decide `confirmed` or
`rejected`, and record the verdict BEFORE editing. Only confirmed defects are
applied. A rejected audit row is left as it was and recorded.

WHAT YOU MAY CHANGE:
  * Correct a confirmed `defective` concern in `concerns/JF_concerns.json|md`:
    source/author (to a staged human file), quote, disposition, location,
    action, summary, evidence_needed. The quote must stay VERBATIM in the named
    human file, preserving the reviewer's typos, wrong punctuation and
    capitalization; if the audit proposes a replacement quote, re-locate it in
    the human text before applying it. Never "fix" a reviewer's prose.
  * Drop a confirmed `dropped` concern (and its JF finding).
  * Merge a confirmed `duplicate`: keep the surviving id, add the dropped row's
    source to the survivor's `source`, remove the duplicate row.
  * Regenerate `guided_review/findings.json`, `guided_review/findings.md` and
    `guided_review/artifacts/JF_concerns.md` EXACTLY from the repaired ledger:
    ONE JF finding per `to-fix`/`manual` concern, no other finding. Keep the
    finding list's `coverage` rows (scope, and LLM-pre-filter only when that
    stream is present); they are not concern findings.
  * Update `concerns/SEED_COVERAGE.md` so every seeded block is still disposed:
    a block that only mapped to a dropped concern becomes
    `skipped — dropped by the concern audit: <reason>` (or is remapped to the
    surviving concern); never leave a seed id naming a removed concern.

WHAT YOU MAY NOT DO:
  * add a concern, a finding, a quote or a reviewer sentence that is not already
    a HUMAN reviewer's demand;
  * change `base/`, `feedback/`, `concern_audit/` or the manuscript;
  * change a concern's provenance to a non-human source;
  * apply a correction the audit did not propose, or invent a replacement value.

If there is nothing to apply, copy the ledger/finding list unchanged and write
ONE `no-change` row per audit id (an empty `rows` list is a FAILED repair: every
audit row must be accounted for).

WRITE:
  * concern_repair/REPAIR_LEDGER.json:
    {{"round": {int(r)},
      "rows": [{{"id": "R1-1",
                 "audit_verdict": "confirmed|defective|dropped",
                 "verdict": "confirmed|rejected",
                 "action": "kept|corrected|merged|dropped|no-change",
                 "reason": "...", "evidence": "..."}}],
      "counts": {{"input": N, "kept": N, "corrected": N, "merged": N, "dropped": N,
                  "rejected": N}},
      "notes": "..."}}
    ONE row per audit id, no extras.
  * concern_repair/REPAIR_LOG.md — the human-readable record, including every
    rejected audit row and what was left in place.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "concerns", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step (stage "concerns" is the
deliverable's contract; this run is its repair), AFTER the pre-flight below.
{write_post_self_audit_block("concern_repair")}

{selfcheck_block("concern_repair", sb.name, int(r), sb)}
""", [], "concern_repair", execution_profile)


def materialize_concern_repair(ctx: Ctx, r: int) -> dict:
    rid = rid_concern_repair(r)
    con_rec = _require_done(ctx, rid_concerns(r),
                            "the concern repair edits the generated concern ledger")
    aud_rec = _require_done(ctx, rid_concern_audit(r),
                            "the concern repair consumes the independent concern audit")
    a1 = ctx.run(rid_a1(r))
    if a1 is None or a1.get("status") != "done":
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} is not done")
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    src = ctx.sandbox_of(con_rec)
    ensure_copy(src / "concerns", sb / "concerns")
    ensure_copy(src / GUIDED_REVIEW_DIR, sb / GUIDED_REVIEW_DIR)
    if (src / "feedback").is_dir():
        ensure_copy(src / "feedback", sb / "feedback")
    ensure_copy(ctx.sandbox_of(aud_rec) / CONCERN_AUDIT_DIRNAME,
                sb / CONCERN_AUDIT_DIRNAME)
    safe_mkdir(sb / CONCERN_REPAIR_DIRNAME)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              with_prior_failure(
                                  concern_repair_prompt(
                                      ctx, sb, r,
                                      execution_profile=execution_profile_of(ctx)), note)
                              + shared_blocks()))
    rec = ctx.register(rid, "concern_repair", r, f"runs/{rid}",
                       upstream_run_id=rid_concern_audit(r))
    # The repaired ledger records the same feedback-file list as the generated
    # one; without this it always published `files: []` (F012).
    rec["feedback_files"] = list(con_rec.get("feedback_files") or [])
    rec["llm_feedback_files"] = list(con_rec.get("llm_feedback_files") or [])
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR,
                                                          follow_dir_links=True),
                              "concern_audit": hash_manifest(sb / CONCERN_AUDIT_DIRNAME)}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True)
    # The original ledger/finding list the repair starts from (these paths are
    # OUTPUTS in this sandbox, so they cannot sit in inputs_manifest).
    rec["concern_repair_source"] = {
        "concerns": hash_manifest(src / "concerns"),
        "guided_review": hash_manifest(src / GUIDED_REVIEW_DIR),
    }
    return rec


def _repair_counts_problems(doc, rows, rel: str, keys) -> list:
    """The repair ledger's `counts` summary must describe its own rows.

    The counts object is the human/decision summary a later session reads; it
    used to be accepted absent, empty, negative or of the wrong type (F054).
    `input` is the row count and every action/verdict count is derived from the
    rows; `kept` is the remainder (rows left in place, a rejected row included).
    """
    errs = []
    counts = doc.get("counts")
    if not isinstance(counts, dict):
        return [f"{rel}: `counts` must be an object with {', '.join(keys)}"]
    for _k in keys:
        if _k not in counts:
            errs.append(f"{rel}: `counts.{_k}` is missing")
            continue
        _v = counts.get(_k)
        if type(_v) is not int or _v < 0:
            errs.append(f"{rel}: `counts.{_k}` must be a non-negative integer, got {_v!r}")
    if errs:
        return errs
    want = {"input": len(rows)}
    for _k in keys:
        if _k in ("input", "kept"):
            continue
        if _k == "rejected":
            want[_k] = sum(1 for r in rows
                           if str(r.get("verdict") or "").strip() == "rejected")
        else:
            want[_k] = sum(1 for r in rows
                           if str(r.get("action") or "").strip() == _k)
    for _k in keys:
        if _k == "kept":
            continue
        if counts.get(_k) != want.get(_k, 0):
            errs.append(f"{rel}: `counts.{_k}` is {counts.get(_k)!r} but the rows say "
                        f"{want.get(_k, 0)}")
    if "kept" in keys:
        # "kept" is the one ambiguous summary term (a rejected row may or may not
        # be counted as kept); hold it to the remaining-row bound instead of one
        # interpretation, so a legitimate ledger is not rejected (F054).
        _remaining = len(rows) - sum(want.get(k, 0) for k in ("corrected", "merged", "dropped"))
        if counts.get("kept") > _remaining:
            errs.append(f"{rel}: `counts.kept` is {counts.get('kept')!r} but only "
                        f"{_remaining} row(s) remain after corrected/merged/dropped")
    return errs


def concern_repair_ledger_problems(sb: Path, audit, original_rows, repaired_rows) -> list:
    errs = []
    path = sb / CONCERN_REPAIR_LEDGER_REL
    if not path.is_file():
        return [f"{CONCERN_REPAIR_LEDGER_REL} is missing: the repair's per-row verdicts are "
                f"the record a different session re-checks"]
    doc = read_json(path, revive=False, lenient=True)
    if not isinstance(doc, dict):
        return [f"{CONCERN_REPAIR_LEDGER_REL} does not parse as a JSON object"]
    _raw_rows, _rows_bad = _list_member(doc, "rows", CONCERN_REPAIR_LEDGER_REL)
    if _rows_bad:
        return [_rows_bad]
    rows = [r for r in _raw_rows if isinstance(r, dict)]
    audit_rows = _rows_by_id((audit or {}).get("rows") if isinstance(audit, dict) else [])
    # `None` means the caller (the sandbox pre-flight) cannot see the
    # pre-repair ledger: skip only the comparisons that need the original.
    have_orig = isinstance(original_rows, list)
    orig = _rows_by_id(original_rows)
    new = _rows_by_id(repaired_rows)
    errs.extend(_repair_counts_problems(
        doc, rows, CONCERN_REPAIR_LEDGER_REL,
        ("input", "kept", "corrected", "merged", "dropped", "rejected")))
    got = [str(r.get("id") or "") for r in rows]
    want = list(audit_rows)
    dups = sorted({x for x in got if x and got.count(x) > 1})
    if dups:
        errs.append(f"{CONCERN_REPAIR_LEDGER_REL}: id(s) appear more than once: "
                    f"{', '.join(dups[:6])}")
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        errs.append(f"{CONCERN_REPAIR_LEDGER_REL} does not account for {len(missing)} audit "
                    f"row(s): {', '.join(missing[:6])}")
    if extra:
        errs.append(f"{CONCERN_REPAIR_LEDGER_REL} names {len(extra)} row(s) the audit never "
                    f"disposed: {', '.join(extra[:6])}")
    for row in rows:
        cid = str(row.get("id") or "")
        verdict = str(row.get("verdict") or "").strip()
        action = str(row.get("action") or "").strip()
        if verdict not in REPAIR_VERDICTS:
            errs.append(f"repair row {cid!r}: verdict {verdict!r} must be confirmed/rejected")
            continue
        if action not in REPAIR_ACTIONS:
            errs.append(f"repair row {cid!r}: action {action!r} must be one of "
                        f"{', '.join(REPAIR_ACTIONS)}")
        if not _triage_reason_ok(row.get("reason")):
            errs.append(f"repair row {cid!r}: `reason` is empty/filler; name the evidence "
                        f"you re-checked")
        if not str(row.get("evidence") or "").strip():
            errs.append(f"repair row {cid!r}: `evidence` is empty")
        if verdict == "rejected" and action == "corrected":
            errs.append(f"repair row {cid!r}: a rejected audit row cannot also be corrected")
        elif verdict == "rejected" and action not in ("kept", "no-change"):
            errs.append(f"repair row {cid!r}: a rejected audit row cannot record action "
                        f"{action!r}; only kept/no-change leaves the row unchanged")
        if have_orig and verdict == "rejected" and new.get(cid) != orig.get(cid):
            errs.append(f"repair row {cid!r}: a rejected audit row must be left unchanged")
        if have_orig and verdict == "confirmed" and action in ("kept", "no-change") \
                and new.get(cid) != orig.get(cid):
            errs.append(f"repair row {cid!r}: a no-change/kept row must be byte-identical to "
                        f"the generated concern")
        # The audit VALIDATOR accepts a padded verdict (it strips), so the
        # repair's comparison must strip both sides too or no repair row can
        # ever match `"defective "` (F24).
        av = str((audit_rows.get(cid) or {}).get("verdict") or "").strip()
        _recorded_av = str(row.get("audit_verdict") or "").strip()
        if cid in audit_rows and _recorded_av != av:
            # The repair's record of what the audit said must be true (F048).
            errs.append(f"repair row {cid!r}: audit_verdict {_recorded_av!r} does not "
                        f"match the audit's verdict {av!r}")
        if av == "dropped":
            if verdict == "confirmed":
                if cid in new:
                    errs.append(f"repair row {cid!r}: the audit dropped this concern and the "
                                f"repair confirmed the drop, but the repaired ledger still "
                                f"carries it")
                if action not in ("dropped",):
                    errs.append(f"repair row {cid!r}: a confirmed drop must record action "
                                f"'dropped'")
            elif verdict == "rejected" and cid not in new:
                errs.append(f"repair row {cid!r}: the repair rejected the audit's drop, so the "
                            f"concern must remain in the repaired ledger")
        elif av in ("confirmed", "defective"):
            if cid not in new and not (verdict == "confirmed" and action == "merged"):
                errs.append(f"repair row {cid!r}: the audit did not drop this concern, but the "
                            f"repaired ledger lost it")
            if action == "dropped":
                errs.append(f"repair row {cid!r}: the audit did not drop this concern; the "
                            f"repair may not drop it on its own")
            if av == "confirmed" and verdict == "confirmed" and action in ("corrected", "merged"):
                errs.append(f"repair row {cid!r}: the audit found no defect, so the repair may "
                            f"not correct or merge the row")
            if av == "defective" and verdict == "confirmed" and action in ("no-change", "kept"):
                errs.append(f"repair row {cid!r}: the audit found a defect and the repair "
                            f"confirmed it; record `corrected` (or reject the audit row)")
            if have_orig and av == "defective" and verdict == "confirmed" \
                    and action == "corrected" and new.get(cid) == orig.get(cid):
                # A "correction" that leaves the defective concern byte-identical
                # is not a repair: the reviser would consume the same defect (F001).
                errs.append(f"repair row {cid!r}: action 'corrected' but the repaired concern "
                            f"is byte-identical to the generated one")
            _defs = _defect_rows((audit_rows.get(cid) or {}).get("defects"))
            # A `corrected` row must apply the AUDITED replacement, not merely
            # change some byte: an unrelated summary edit left the defect in
            # place and still passed (F001).
            if av == "defective" and verdict == "confirmed" and action == "corrected":
                # Bind the correction to the FIELD that carries the audited wrong
                # value. Flattening the whole row refused a legitimate correction
                # whenever the same substring also occurred in an unrelated field
                # (e.g. the source filename "editor2.txt" for wrong "2"), even
                # though the corrected field no longer carried it (F028).
                _orig_row = orig.get(cid) or {}
                _new_row = new.get(cid) or {}
                for _d in _defs:
                    if not have_orig:
                        break
                    _wrong = str(_d.get("wrong") or "").strip()
                    _correct = str(_d.get("correct") or "").strip()
                    if not (_wrong and _correct):
                        continue
                    if _wrong == _correct:
                        # Fail closed: an un-bindable defect must not license an
                        # arbitrary edit to the concern (F112).
                        errs.append(
                            f"repair row {cid!r}: the audited defect has wrong == "
                            f"correct ({_wrong!r}); no replacement can be bound")
                        break
                    _applied = False
                    for _key in set(_orig_row) | set(_new_row):
                        _before = _orig_row.get(_key)
                        _after = _new_row.get(_key)
                        if not isinstance(_before, str) or not isinstance(_after, str):
                            continue
                        if _wrong in _before and _correct in _after \
                                and _wrong not in _after:
                            _applied = True
                            break
                    if not _applied:
                        errs.append(
                            f"repair row {cid!r}: the audited replacement {_correct!r} "
                            f"is not applied in any field that carried the wrong value "
                            f"{_wrong!r}; bind the correction to the audit's "
                            f"wrong/correct values")
                        break
            _dups = [d for d in _defs if str(d.get("type")) == "duplicate"]
            if _dups and verdict == "confirmed" and action != "merged":
                errs.append(f"repair row {cid!r}: the audit found a duplicate; a confirmed "
                            f"repair must record action 'merged'")
            if action == "merged":
                if not _dups:
                    errs.append(f"repair row {cid!r}: action 'merged' needs an audited "
                                f"duplicate defect")
                for _d in _dups:
                    _keep = str(_d.get("correct") or "").strip()
                    if cid in new:
                        errs.append(f"repair row {cid!r}: the merged duplicate is still in "
                                    f"the repaired ledger")
                    if _keep and _keep not in new:
                        errs.append(f"repair row {cid!r}: the duplicate's surviving id "
                                    f"{_keep!r} is absent from the repaired ledger")
                    if _keep and _keep in new and cid in orig:
                        # The merge carries the DROPPED row's evidence into the
                        # survivor: every source of the duplicate must now be
                        # named by the surviving concern.
                        _dropped = {s.strip() for s in
                                    re.split(r"\s*;\s*|\s+\+\s+",
                                             str((orig.get(cid) or {}).get("source") or ""))
                                    if s.strip()}
                        _kept = {s.strip() for s in
                                 re.split(r"\s*;\s*|\s+\+\s+",
                                          str((new.get(_keep) or {}).get("source") or ""))
                                 if s.strip()}
                        _lost = sorted(_dropped - _kept)
                        if _lost:
                            errs.append(
                                f"repair row {cid!r}: merged into {_keep!r} but the "
                                f"survivor's `source` does not carry the duplicate's "
                                f"source(s) {', '.join(_lost)}: two reviewers' evidence "
                                f"must not collapse into one")
    if have_orig:
        for cid in sorted(set(new) - set(orig)):
            errs.append(f"the repaired ledger added concern {cid!r}: the repair may not invent a "
                        f"concern")
    return errs


def postcheck_concern_repair(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "concerns", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    errs.extend(original_submission_staging_problems(ctx, sb))
    # The repaired ledger and finding list must satisfy the SAME contract as the
    # generated ones; the repair cannot loosen it.
    data = journal_ledger_problems(ctx, sb, errs, warns, require_seed=True)
    errs.extend(_concern_location_problems(data.get("concerns"), sb))
    for _row in (data.get("concerns") or []):
        if isinstance(_row, dict) and not str(_row.get("author") or "").strip():
            errs.append(f"concern {_row.get('id')!r}: the repaired ledger still has an empty "
                        f"`author`; the repair must dispose the attribution")
    if data.get("unverified_authors"):
        errs.append("the repaired ledger still has an author the cited source does not "
                    "support: " + ", ".join(str(x) for x in data["unverified_authors"][:6]))
    ferrs, fwarns, counts = concerns_finding_list_problems(sb, data)
    errs.extend(ferrs)
    warns.extend(fwarns)
    con_rec = ctx.run(rid_concerns(rec.get("round")))
    aud_rec = ctx.run(rid_concern_audit(rec.get("round")))
    if con_rec is None or aud_rec is None:
        errs.append("the concern-repair postcheck cannot find the generated ledger or the "
                    "audit it consumed")
    else:
        # The repair's provenance must be checked against the ledger/finding
        # list it says it started from: a later rebuild of the concerns run
        # could otherwise be silently paired with this repair (F087).
        _source = rec.get("concern_repair_source") or {}
        if not isinstance(_source, dict) or not _source:
            warns.append("this concern repair records no `concern_repair_source`; its "
                         "source digests cannot be verified")
        else:
            try:
                _cur_source = {
                    "concerns": hash_manifest(ctx.sandbox_of(con_rec) / "concerns"),
                    "guided_review": hash_manifest(ctx.sandbox_of(con_rec)
                                                   / GUIDED_REVIEW_DIR),
                }
            except (OSError, ValueError) as _e:
                _cur_source = None
                errs.append(f"cannot re-hash the concern repair's source runs: {_e}")
            if _cur_source is not None and _cur_source != _source:
                errs.append(
                    "the concern repair's recorded source digests do not match the "
                    "current concerns/guided_review bytes: the repair was built from a "
                    "different ledger generation and cannot be accepted")
        original = journal_concern_rows(ctx.sandbox_of(con_rec))
        audit = read_json(ctx.sandbox_of(aud_rec) / CONCERN_AUDIT_JSON_REL,
                          revive=False, lenient=True)
        if not isinstance(audit, dict):
            # A missing/unreadable audit made `want` empty, so a no-op repair
            # ledger passed the mandatory re-validation gate (F77).
            errs.append(f"{CONCERN_AUDIT_JSON_REL} is missing or unreadable in the audit "
                        f"run's sandbox; the repair ledger cannot be re-validated")
        errs.extend(concern_repair_ledger_problems(
            sb, audit, original, journal_concern_rows(sb)))
        # A dropped concern may not survive anywhere in the finding list.
        audit_rows = _rows_by_id((audit or {}).get("rows") if isinstance(audit, dict) else [])
        repair_doc = read_json(sb / CONCERN_REPAIR_LEDGER_REL,
                                revive=False, lenient=True) or {}
        repair_rows = _rows_by_id(repair_doc.get("rows") if isinstance(repair_doc, dict) else [])
        dropped_ids = {cid for cid, a in audit_rows.items()
                       if str(a.get("verdict") or "").strip() == "dropped"
                       and str((repair_rows.get(cid) or {}).get("verdict")
                               or "").strip() == "confirmed"}
        if dropped_ids:
            _findings_doc = read_json(sb / FINDINGS_REL, revive=False, lenient=True) or {}
            if not isinstance(_findings_doc, dict):
                # `concerns_finding_list_problems` already reported the malformed
                # list; record the coverage gap instead of crashing here.
                errs.append(f"{FINDINGS_REL} does not parse as a JSON object, so whether a "
                            f"dropped concern still survives in the finding list was NOT "
                            f"checked")
                _findings_doc = {}
            _findings_rows = _findings_doc.get("findings")
            if _findings_doc and not isinstance(_findings_rows, list):
                errs.append(f"{FINDINGS_REL} has a non-list `findings` member, so whether a "
                            f"dropped concern still survives in the finding list was NOT "
                            f"checked")
                _findings_rows = []
            for f in (_findings_rows or []):
                if isinstance(f, dict) and str(f.get("concern") or "") in dropped_ids:
                    errs.append(f"finding {f.get('id')!r} still answers dropped concern "
                                f"{f.get('concern')!r}")
    if counts:
        rec["concerns"] = dict(counts, files=rec.get("feedback_files") or [])
    if not (sb / CONCERN_REPAIR_LOG_REL).is_file():
        warns.append(f"{CONCERN_REPAIR_LOG_REL} (the repair's human-readable record) is "
                     f"missing")
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


def _response_plan_note() -> str:
    return """  * response_plan/ — when present, the point-by-point response written BEFORE
    the revision (READ-ONLY): preserve its verbatim reviewer quotations and
    intended answers, reconcile them with the final package, and fill the
    actual changes/status. It is a plan, not a source of facts."""


def attach_response_plan(ctx, r: int, sb: Path, rec: dict) -> None:
    """Stage the pre-revise response plan into the final response sandbox."""
    if not (journal_has_feedback(ctx) and journal_needs_response(ctx)):
        return
    _d = ctx.run(rid_response_draft(r))
    if _d is None or _d.get("status") != "done":
        return
    ensure_copy(ctx.sandbox_of(_d) / "response", sb / "response_plan")
    rec["draft_run_id"] = rid_response_draft(r)
    if (sb / "response_plan").is_dir():
        rec["inputs_manifest"]["response_plan"] = hash_manifest(sb / "response_plan")


# ---------------------------------------------------------------------
# RESPONSE DRAFT (written BEFORE the manuscript revision)
# ---------------------------------------------------------------------

def response_draft_prompt(ctx: Ctx, sb: Path, r: int, execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    ledger = journal_concern_ledger(_journal_concern_source(ctx, r))
    ids = [str(c.get("id") or "") for c in (ledger.get("concerns") or [])
           if isinstance(c, dict)]
    return page_stage_prompt(sb, write_pre_verification_block("response_draft") + "\n"
                            + f"""POINT-BY-POINT RESPONSE — DRAFT PLAN (written BEFORE the manuscript is revised)

Your sandbox:
  base/                    the manuscript the concerns are about (read-only)
  non-revised/             the pristine original (read-only)
  concerns/                the concern ledger of record (the repaired ledger in
                           major/minor; the feedback ledger in resubmit) — read-only
  feedback/files/          the ORIGINAL human feedback files (read-only)
  feedback/text/           the same files as plain text; quote from THIS
  feedback/llm/            the admitted LLM review, when the mode stages it:
                           quote an LLM-only concern from feedback/llm/text, never
                           label it a human reviewer
  response/                YOUR OUTPUT: the response plan

This draft is written FIRST, before the revision. It fixes two things that must
not drift while the manuscript is being edited:
  1. the reviewer's own words, quoted CHARACTER-FOR-CHARACTER (typos, wrong
     punctuation and capitalization preserved — never clean them up); and
  2. the authors' intended answer to every concern.
The manuscript revision then implements this plan, and a later stage reconciles
the same letter with the final package (actual changes/statuses). This draft
must NOT claim that a change has already been made.

TASK — one block per repaired concern id, exactly once:
{', '.join(ids) if ids else '(the repaired ledger lists no concerns)'}

WRITE:
  * response/RESPONSE_TO_REVIEWERS.md — one block per concern:
      ## <id> — <short title>
      **Comment:** "<the reviewer's verbatim quotation from feedback/text/>"
      **Response:** the authors' intended answer (what will be done, or why not)
      **Planned changes:** <file:location — the planned edit>, one line per
      planned change; write "none" when no edit is planned
  * response/response_map.json — one row per concern:
      {{"id": "<concern id>",
        "status": "planned" | "already-addressed" | "not-applicable",
        "response": "<one-sentence intended answer>",
        "changes": [], "new_data": []}}
    `changes`/`new_data` stay EMPTY in the draft: they are completed-work
    claims and belong to the final letter. `already-addressed` is valid only
    when the repaired ledger marks the concern already-addressed; it names the
    base/ location in `response`. `not-applicable` gives the rationale.

RULES:
  * every `**Comment:**` is the reviewer's own text, not a paraphrase and not a
    cleaned-up version; preserve typos, wrong punctuation and capitalization.
  * one row/block per concern id, no extras, no omissions.
  * do not edit base/, non-revised/, concerns/ or feedback/; do not edit the
    manuscript; do not write a final claim ("we added ...") here.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "response_draft", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step, AFTER the pre-flight below.
{write_post_self_audit_block("response_draft")}

{selfcheck_block("response_draft", sb.name, int(r), sb)}
""", [], "response_draft", execution_profile)


def materialize_response_draft(ctx: Ctx, r: int) -> dict:
    rid = rid_response_draft(r)
    con_sb = _journal_concern_source(ctx, r)
    a1 = ctx.run(rid_a1(r))
    if a1 is None or a1.get("status") != "done":
        raise RuntimeError(f"cannot materialize {rid}: {rid_a1(r)} is not done")
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    ensure_copy(ctx.sandbox_of(a1) / "base", sb / "base")
    ensure_pristine_input(ctx, sb / PRISTINE_DIR)
    ensure_copy(con_sb / "concerns", sb / "concerns")
    if (con_sb / "feedback").is_dir():
        ensure_copy(con_sb / "feedback", sb / "feedback")
    safe_mkdir(sb / "response")
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              with_prior_failure(
                                  response_draft_prompt(
                                      ctx, sb, r,
                                      execution_profile=execution_profile_of(ctx)), note)
                              + shared_blocks()))
    rec = ctx.register(rid, "response_draft", r, f"runs/{rid}",
                       upstream_run_id=_concern_source_rid(ctx, r))
    rec["write_audit"] = write_audit_policy(ctx, None, "response_draft_audit")
    rec["inputs_manifest"] = {"base": hash_manifest(sb / "base"),
                              PRISTINE_DIR: hash_manifest(sb / PRISTINE_DIR,
                                                          follow_dir_links=True),
                              "concerns": hash_manifest(sb / "concerns")}
    if (sb / "feedback").is_dir():
        rec["inputs_manifest"]["feedback"] = hash_manifest(sb / "feedback",
                                                          follow_dir_links=True)
    return rec


# First-person perfect/past and passive completed-work claims. The draft is a
# PLAN written BEFORE the revision, so "we have added ..." is a final claim the
# prompt forbids; only `**Changes:**` lines were checked, so the same claim in
# the `**Response:**` prose passed (F42-20261126).
_RESPONSE_CHANGE_VERBS = (
    r"added|changed|revised|rewritten|rewrote|removed|deleted|replaced|updated|"
    r"corrected|fixed|implemented|expanded|shortened|moved|restructured")
_RESPONSE_NEUTRAL_VERBS = (
    r"conducted|performed|used|included|obtained|collected|tested|evaluated|"
    r"generated|built|re-?analys[ei]d|re-?ran")
_RESPONSE_ACTION_VERBS = (
    _RESPONSE_CHANGE_VERBS + r"|" + _RESPONSE_NEUTRAL_VERBS)
_RESPONSE_COMPLETED_CLAIM_RE = re.compile(
    r"(?i)\b(?:we|the\s+authors?)\s+"
    # A common adverb may sit between the subject and the auxiliary (F117).
    r"(?:(?:also|further|then|additionally|subsequently)\s+)?"
    r"(?:"
    # Perfect tense claims ANY completed action verb.
    r"(?:have|has|had)\s+(?:already\s+)?(?:" + _RESPONSE_ACTION_VERBS + r")\b"
    r"|already\s+(?:" + _RESPONSE_ACTION_VERBS + r")\b"
    # Plain past tense is a completed-work claim only for a revision-change
    # verb; neutral descriptions of the submitted study ("We used ...",
    # "We tested ...", "The authors included ...") are not revision claims.
    r"|(?:" + _RESPONSE_CHANGE_VERBS + r")\b"
    r"|(?:" + _RESPONSE_NEUTRAL_VERBS + r")\s+(?:[A-Za-z0-9-]+\s+){0,2}"
    r"(?:new|additional|another|further|supplementary)\b"
    r")"
    r"|\b(?:has|have|had)\s+been\s+(?:added|changed|revised|rewritten|removed|deleted|"
    r"replaced|updated|corrected|fixed|implemented)\b")


def response_completed_claim(text):
    """The completed-work claim in a draft answer, or None."""
    return _RESPONSE_COMPLETED_CLAIM_RE.search(str(text or ""))


def _planned_path_in_base(sb, rel) -> bool:
    """True when `rel` resolves to a REGULAR file INSIDE this sandbox's base/.

    `(sb/'base'/rel).is_file()` accepted `sub/../../outside.txt` whenever the
    resolved host path existed, so a plan could direct edits outside the base
    package (F058).
    """
    base = (Path(sb) / "base").resolve()
    try:
        target = (base / str(rel)).resolve()
        target.relative_to(base)
    except (OSError, RuntimeError, ValueError):
        return False
    return target.is_file()


def response_planned_change_paths(letter: str) -> dict:
    """{concern id: [path or None for 'none']} from `**Planned changes:**` lines.

    The draft prompt requires a planned-change line per block, but only the
    final `**Changes:**` claims were parsed; a plan with no line (or an invented
    path) passed untouched (F009).
    """
    out = {}
    # The sibling response parsers all mask fenced code first; splitting the raw
    # letter let a `## R1-1` + `**Planned changes:**` inside a sample satisfy the
    # draft gate for a block that carries no real plan.
    masked = _markdown_outside_fences(letter)
    for part in re.split(r"(?m)^##\s+", masked)[1:]:
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if not m:
            continue
        # The header's payload may be inline or a bulleted/list block on the
        # following lines, ending at the next bold field or heading. The old
        # `^\s*\*\*` regex let `\s*` cross the newline and captured only the
        # first bullet, treating its `-` as the path and ignoring the rest.
        raw_lines = part.splitlines()
        payloads = []
        i = 0
        while i < len(raw_lines):
            hm = re.match(r"^\s*\*\*Planned changes:\*\*(.*)$", raw_lines[i])
            if not hm:
                i += 1
                continue
            first = hm.group(1).strip()
            if first:
                payloads.append(first)
            i += 1
            while i < len(raw_lines):
                nxt = raw_lines[i]
                if (re.match(r"^\s*\*\*[A-Za-z][^*]*\*\*", nxt)
                        or re.match(r"^\s*#{1,6}\s", nxt)):
                    break
                item = nxt.strip()
                i += 1
                if not item:
                    continue
                payloads.append(item)
        lines = payloads
        if not lines:
            continue
        paths = []
        for line in lines:
            payload = re.sub(r"^(?:[-*+]|\d+[.)])\s+", "", line.strip()).strip()
            payload = payload.strip("<>").strip()
            if payload.lower().strip(" .;") in ("none", "no change", "no changes"):
                paths.append(None)
                continue
            pm = re.match(r"([^:\s]+):", payload)
            candidate = pm.group(1) if pm else (payload.split()[0] if payload.split() else "")
            candidate = candidate.strip("<>`'\"")
            if candidate.startswith("base/"):
                candidate = candidate[5:]
            if candidate.startswith("./"):
                candidate = candidate[2:]
            if candidate and not candidate.startswith(("http:", "https:")):
                paths.append(candidate)
            else:
                paths.append("")
        out[m.group(1)] = paths
    return out


def response_draft_artifact_problems(sb: Path, ledger_rows: list, ctx=None) -> list:
    """Ctx-free checks of the response-draft plan letter and map.

    Shared by `postcheck_response_draft` and the sandbox pre-flight so a draft
    missing blocks/comments/answers/planned changes is reported before the
    marker is written (F13). The ledger comes from the caller: the postcheck
    reads the round's concern source, the pre-flight reads the sandbox copy.
    """
    errs = []
    rows = [c for c in (ledger_rows or []) if isinstance(c, dict)]
    by_id = _rows_by_id(rows)
    want = list(by_id)
    md = sb / JOURNAL_RESPONSE_MD_REL
    letter = read_text_bounded(md) if md.is_file() else ""
    if not letter:
        errs.append(f"{JOURNAL_RESPONSE_MD_REL} is missing/empty: the draft letter is the "
                    f"deliverable of this stage")
        letter = ""
    comments = response_comment_quotes(letter)
    answers = response_answers(letter)
    planned = response_planned_change_paths(letter)
    for cid, answer in answers.items():
        _claim = response_completed_claim(answer)
        if _claim:
            errs.append(f"response draft {cid!r}: the **Response:** prose claims completed "
                        f"work ({_claim.group(0)!r}); this letter is written BEFORE the "
                        f"revision -- state the intended answer/planned change, not a final "
                        f"claim")
    if letter and response_letter_change_paths(letter):
        errs.append("the draft letter carries a `**Changes:**` claim: this is written "
                    "BEFORE the revision; use `**Planned changes:**` and keep the map's "
                    "`changes`/`new_data` empty")
    for cid in want:
        mentions = response_heading_occurrences(cid, letter) if letter else 0
        if mentions != 1:
            errs.append(f"response draft: concern {cid!r} needs exactly one `## {cid}` block "
                        f"(found {mentions})")
            continue
        comment = comments.get(cid)
        quote = " ".join(str((by_id.get(cid) or {}).get("quote") or "").split())
        if not comment:
            errs.append(f"response draft {cid!r}: no **Comment:** line")
        elif not response_comment_verifies(ctx, sb, by_id.get(cid), comment, quote):
            errs.append(f"response draft {cid!r}: the Comment quotation is not the human "
                        f"reviewer's verbatim text (preserve typos and punctuation)")
        if not answers.get(cid):
            errs.append(f"response draft {cid!r}: no non-empty **Response:** line")
        _planned = planned.get(cid)
        if _planned is None:
            errs.append(f"response draft {cid!r}: no `**Planned changes:**` line (write "
                        f"`none` when no edit is planned)")
        else:
            for rel in _planned:
                if rel is None:
                    continue
                if not rel:
                    errs.append(f"response draft {cid!r}: a `**Planned changes:**` line does "
                                f"not name a file:location")
                elif not _planned_path_in_base(sb, rel):
                    errs.append(f"response draft {cid!r}: the planned change names {rel!r}, "
                                f"which is not a file in base/")
    data = read_json(sb / JOURNAL_RESPONSE_MAP_REL, revive=False, lenient=True)
    if not isinstance(data, dict):
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} is missing/unparsable")
    else:
        _raw_rows = data.get("rows")
        map_rows = [x for x in (_raw_rows if isinstance(_raw_rows, list) else [])
                    if isinstance(x, dict)]
        got = [str(x.get("id") or "") for x in map_rows]
        if sorted(got) != sorted(want):
            errs.append(f"{JOURNAL_RESPONSE_MAP_REL} must carry exactly the repaired concern "
                        f"ids (got {sorted(got)}, want {sorted(want)})")
        for row in map_rows:
            cid = str(row.get("id") or "")
            status = str(row.get("status") or "").strip()
            if status not in ("planned", "already-addressed", "not-applicable"):
                errs.append(f"response draft {cid!r}: status {status!r} must be planned/"
                            f"already-addressed/not-applicable (completed-work statuses belong "
                            f"to the final letter)")
            if not str(row.get("response") or "").strip():
                errs.append(f"response draft {cid!r}: the response sentence is empty")
            if row.get("changes") or row.get("new_data"):
                errs.append(f"response draft {cid!r}: the draft must not claim completed "
                            f"changes/new data; keep `changes`/`new_data` empty")
            if status == "already-addressed"                     and str((by_id.get(cid) or {}).get("disposition")) != "already-addressed":
                errs.append(f"response draft {cid!r}: status 'already-addressed' is not the "
                            f"repaired ledger's disposition")
    return errs


def postcheck_response_draft(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    r = int(rec.get("round") or 1)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "response_draft", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    ledger = journal_concern_ledger(_journal_concern_source(ctx, r))
    errs.extend(response_draft_artifact_problems(
        sb, ledger.get("concerns") or [], ctx))
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# ---------------------------------------------------------------------
# RESPONSE AUDIT
# ---------------------------------------------------------------------

def response_audit_prompt(ctx: Ctx, sb: Path, r: int, target_label: str, execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    ledger = journal_concern_ledger(_journal_concern_source(ctx, r))
    ids = [str(c.get("id") or "") for c in (ledger.get("concerns") or [])
           if isinstance(c, dict)]
    return page_stage_prompt(sb, f"""RESPONSE AUDIT — independent check of the response-to-reviewers
deliverable (round {int(r)}; read-only. You did NOT write the letter.)

Your sandbox:
  target/                 the FINAL package the letter describes (read-only)
  previous_package/       the pre-revision package, when staged (read-only)
  concerns/               the REPAIRED concern ledger (human, plus the admitted
                           LLM rows in resubmit/transfer) (read-only)
  feedback/               the staged feedback files + text (read-only)
  response/               the deliverable under audit:
                          RESPONSE_TO_REVIEWERS.md + response_map.json (READ-ONLY)
  response_audit/         YOUR OUTPUT DIR

The letter is an LLM-written deliverable. The mechanical postcheck already
verifies block/quote/path/span conventions; your job is the semantic half: does
each block actually answer the concern truthfully, and does every claim match
what the final package and the revision ledger actually contain?

TASK — dispose EVERY concern id exactly once:
{', '.join(ids) if ids else '(the repaired ledger lists no concerns)'}

For each id choose:
  * `confirmed` — the letter's block answers the concern truthfully: the comment
    quote is the ledger's quote AND is the reviewer's own text character-for-
    character (typos, wrong punctuation and capitalization included — never
    cleaned up), the response states nothing the package does not support, the
    status is right, and every cited change/new-data file and span exists in
    target/.
  * `defective` — at least one defect. Give one `defects` row per defect with:
      - `location` (response/...:line or response_map.json row),
      - `wrong` (the exact current text/citation/status),
      - `correct` (the exact replacement, or the true supported statement),
      - `basis` (the package file:line, ledger row, revision-ledger row or
        re-runnable check that decides it).

Defect types:
  missing-answer        no real answer to the concern
  unsupported-claim     claims a change/result the package does not contain
  wrong-citation        cites the wrong file/location/span
  non-verbatim-quote    the Comment quote is not the ledger's verified quote
  wrong-status          addressed/partially-addressed/planned/... is wrong
  overclaim             claims more than the package supports
  underclaim            does less than the package supports (optional, lower priority)
  inconsistent-map      the letter and response_map.json disagree
  non-human-concern     the letter answers an item that is not in the repaired ledger
  other                 say exactly what

A `planned` answer claims nothing done. An `addressed` answer needs a
real change or new-data file in target/. A new-experiment concern needs its new
data. The response must not invent a result, a number, a reviewer sentence, or a
file.

A MANUSCRIPT defect you notice outside the response (a wrong value, a missing
change) goes to `response_audit/UNRESOLVED.md` as an observation with location
and re-runnable evidence. It is NOT a finding and the response repair will not
edit the manuscript.

WRITE:
  * response_audit/RESPONSE_AUDIT.json — exactly:
    {{"round": {int(r)},
      "rows": [{{"id": "R1-1",
                 "verdict": "confirmed|defective",
                 "defects": [{{"type": "<above>", "location": "...",
                               "wrong": "...", "correct": "...", "basis": "..."}}],
                 "reason": "...", "evidence": "..."}}],
      "coverage": [{{"file": "<response/... or concerns/...>", "examined": 1,
                     "defects": 0, "note": "..."}}],
      "notes": "..."}}
    ONE row per ledger id, no extras.
  * response_audit/RESPONSE_AUDIT.md — the same, human-readable.
  * response_audit/coverage.md — what you checked per concern / source and what
    you could not check. The `coverage` JSON must carry one row for
    `response/RESPONSE_TO_REVIEWERS.md` and one for `response/response_map.json`
    (plus any source file you checked).
  * response_audit/UNRESOLVED.md — observations ("none" when none).

Do NOT edit target/, previous_package/, concerns/, feedback/ or response/. Do not
write a letter, a map or a manuscript change.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "response_audit", run_id "{sb.name}",
round {int(r)}, status "complete", confirmed N, defective N) as the very LAST step,
AFTER the pre-flight below.
{selfcheck_block("response_audit", sb.name, int(r), sb)}
""", [], "response_audit", execution_profile)


def materialize_response_audit(ctx: Ctx, r: int) -> dict:
    rid = rid_response_audit(r)
    resp_rec = _require_done(ctx, rid_response(r),
                             "the response audit consumes the response deliverable")
    src = ctx.sandbox_of(resp_rec)
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    for name in ("target", "previous_package", "concerns", "feedback"):
        if (src / name).is_dir():
            ensure_copy(src / name, sb / name)
    ensure_copy(src / "response", sb / "response")
    safe_mkdir(sb / RESPONSE_AUDIT_DIRNAME)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              with_prior_failure(
                                  response_audit_prompt(
                                      ctx, sb, r, "the final package",
                                      execution_profile=execution_profile_of(ctx)), note)
                              + shared_blocks()))
    rec = ctx.register(rid, "response_audit", r, f"runs/{rid}",
                       upstream_run_id=rid_response(r))
    # Bind the done record to the response BYTES it audited: a re-authored
    # letter must be re-audited, not served from this sandbox (F085).
    rec["response_corpus_digest"] = hash_manifest(sb / "response")
    rec["inputs_manifest"] = {}
    for name in ("target", "previous_package", "feedback", "response"):
        if (sb / name).is_dir():
            rec["inputs_manifest"][name] = hash_manifest(sb / name,
                                                         follow_dir_links=True)
    # The ledger is READ-ONLY here but it is not the response's `concerns/` copy
    # in every mode; include it under its own key.
    if (sb / "concerns").is_dir():
        rec["inputs_manifest"]["concerns"] = hash_manifest(sb / "concerns")
    return rec


def response_audit_artifact_problems(audit, concern_ids, sb: Path) -> list:
    errs = []
    if not isinstance(audit, dict):
        return [f"{RESPONSE_AUDIT_JSON_REL} does not parse as a JSON object"]
    _rows, _bad = _list_member(audit, "rows", RESPONSE_AUDIT_JSON_REL)
    if _bad:
        return [_bad]
    rows = [r for r in _rows if isinstance(r, dict)]
    if not rows:
        return [f"{RESPONSE_AUDIT_JSON_REL} carries no disposition rows"]
    want = [str(x) for x in concern_ids]
    got = [str(r.get("id") or "") for r in rows]
    dups = sorted({x for x in got if x and got.count(x) > 1})
    if dups:
        errs.append(f"{RESPONSE_AUDIT_JSON_REL}: id(s) appear more than once: "
                    f"{', '.join(dups[:6])}")
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        errs.append(f"{RESPONSE_AUDIT_JSON_REL} does not dispose {len(missing)} concern(s): "
                    f"{', '.join(missing[:6])}")
    if extra:
        errs.append(f"{RESPONSE_AUDIT_JSON_REL} names {len(extra)} row(s) that are not "
                    f"repaired concerns: {', '.join(extra[:6])}")
    for row in rows:
        cid = str(row.get("id") or "")
        verdict = str(row.get("verdict") or "").strip()
        if verdict not in ("confirmed", "defective"):
            errs.append(f"response {cid}: verdict {verdict!r} must be confirmed/defective")
            continue
        if not _triage_reason_ok(row.get("reason")):
            errs.append(f"response {cid}: `reason` is empty/filler")
        if not _defect_basis_ok(row.get("evidence")):
            errs.append(f"response {cid}: `evidence` is empty or a rubber stamp; name a "
                        f"location, verbatim quote or re-runnable check")
        _raw_defects = row.get("defects")
        defects = [d for d in (_raw_defects if isinstance(_raw_defects, list) else [])
                   if isinstance(d, dict)]
        if verdict == "confirmed" and defects:
            errs.append(f"response {cid}: verdict 'confirmed' must carry no defects")
        elif verdict == "defective":
            if not defects:
                errs.append(f"response {cid}: a defective verdict needs at least one defect")
            for i, d in enumerate(defects, 1):
                typ = str(d.get("type") or "").strip()
                if typ not in RESPONSE_DEFECT_TYPES:
                    errs.append(f"response {cid} defect {i}: type {typ!r} is not one of "
                                f"{', '.join(RESPONSE_DEFECT_TYPES)}")
                for key in ("location", "wrong", "correct", "basis"):
                    if not str(d.get(key) or "").strip():
                        errs.append(f"response {cid} defect {i}: `{key}` is empty")
                _wrong_d = str(d.get("wrong") or "").strip()
                _correct_d = str(d.get("correct") or "").strip()
                if _wrong_d and _wrong_d == _correct_d:
                    errs.append(f"response {cid} defect {i}: `wrong` and `correct` "
                                f"are identical; a defect must describe a change")
                # The concern audit routes the same field through
                # _defect_basis_ok; a one-character `basis` must not discharge
                # the response audit either (F055).
                if str(d.get("basis") or "").strip() \
                        and not _defect_basis_ok(d.get("basis")):
                    errs.append(f"response {cid} defect {i}: `basis` is filler/"
                                f"a rubber stamp; name the file/line or the re-runnable "
                                f"check that establishes the defect")
    errs.extend(_coverage_problems(audit.get("coverage"),
                                   [f for f in ("response/RESPONSE_TO_REVIEWERS.md",
                                                "response/response_map.json")
                                    if (sb / f).is_file()],
                                   RESPONSE_AUDIT_JSON_REL))
    return errs


def postcheck_response_audit(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "response_audit", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    # The deliverable under audit must still satisfy its own mechanical
    # contract; the audit cannot bless a letter the postcheck already rejects.
    resp_rec = ctx.run(rid_response(rec.get("round")))
    if resp_rec is None:
        errs.append("the response audit cannot find the response run it audits")
    else:
        ok, rerrs, rwarns, _ = postcheck_response(ctx, resp_rec)
        errs.extend(rerrs)
        warns.extend(rwarns)
    ledger = journal_concern_ledger(_journal_concern_source(ctx, rec.get("round")))
    ids = [str(c.get("id")) for c in (ledger.get("concerns") or [])
           if isinstance(c, dict) and str(c.get("id") or "")]
    aj = sb / RESPONSE_AUDIT_JSON_REL
    if not aj.is_file():
        errs.append(f"{RESPONSE_AUDIT_JSON_REL} is missing: the audit's dispositions are the "
                    f"deliverable the repair consumes")
    else:
        audit = read_json(aj, revive=False, lenient=True)
        problems = response_audit_artifact_problems(audit, ids, sb)
        errs.extend(problems)
        if not problems and isinstance(audit, dict):
            rows = [r for r in (audit.get("rows") or []) if isinstance(r, dict)]
            rec["response_audit"] = {
                "rows": len(rows),
                "confirmed": sum(1 for r in rows
                                 if str(r.get("verdict") or "").strip() == "confirmed"),
                "defective": sum(1 for r in rows
                                 if str(r.get("verdict") or "").strip() == "defective"),
            }
            if rec["response_audit"]["defective"]:
                warns.append(f"the response audit found {rec['response_audit']['defective']} "
                             f"defective response row(s); the repair will re-validate and "
                             f"apply only confirmed defects")
            elif journal_is_scoped(ctx):
                announce_no_repairable_rows(
                    rec, "response audit found 0 defective rows; the scheduled response "
                         "repair has nothing to change (no-op)")
            else:
                announce_no_bounded_repair(
                    rec, "response audit found 0 defective rows; response repair is skipped")
    if not (sb / RESPONSE_AUDIT_MD_REL).is_file():
        warns.append(f"{RESPONSE_AUDIT_MD_REL} is missing")
    unresolved = sb / RESPONSE_AUDIT_UNRESOLVED_REL
    if unresolved.is_symlink() or (unresolved.exists() and not unresolved.is_file()):
        errs.append(f"{RESPONSE_AUDIT_UNRESOLVED_REL} is a symlink or not a regular file")
    elif not unresolved.is_file():
        errs.append(f"{RESPONSE_AUDIT_UNRESOLVED_REL} is missing (write 'none' when there "
                    f"are no observations)")
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# ---------------------------------------------------------------------
# RESPONSE REPAIR
# ---------------------------------------------------------------------

def response_repair_prompt(ctx: Ctx, sb: Path, r: int, target_label: str, execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    ledger = journal_concern_ledger(_journal_concern_source(ctx, r))
    ids = [str(c.get("id") or "") for c in (ledger.get("concerns") or [])
           if isinstance(c, dict)]
    return page_stage_prompt(sb, write_pre_verification_block("response_repair") + "\n"
                            + f"""RESPONSE REPAIR — apply the independent response audit (one pass,
round {int(r)}; you do NOT edit the manuscript)

Your sandbox:
  target/                 the FINAL package (read-only)
  previous_package/       the pre-revision package, when staged (read-only)
  concerns/               the repaired concern ledger (human, plus the admitted
                           LLM rows in resubmit/transfer) (read-only)
  feedback/               the staged feedback files + text (read-only)
  response/               the deliverable you repair:
                          RESPONSE_TO_REVIEWERS.md + response_map.json (EDITABLE)
  response_audit/         the audit's RESPONSE_AUDIT.json + evidence (READ-ONLY)
  response_plan/          (when present) the point-by-point plan written before the
                           revision (READ-ONLY)
  response_prerepair/     the response/ bytes BEFORE this repair (READ-ONLY; the
                           postcheck proves a no-change run really changed nothing)
  response_repair/        YOUR OUTPUT DIR

You are a FINDING-CONSUMING session: the audit rows are inputs, never a substitute
for re-verification (rule 1B). For EVERY audit row, re-open the letter block, the
map row, the named package file/span and the repaired ledger, decide
`confirmed` or `rejected`, and record the verdict BEFORE editing. Apply only
confirmed defects.

WHAT YOU MAY CHANGE (response/ only):
  * replace a non-verbatim Comment quote with the repaired ledger's verified
    quote, copying the reviewer's text CHARACTER-FOR-CHARACTER (typos, wrong
    punctuation and capitalization included); never "fix" the reviewer's prose;
  * correct a wrong file/location/span citation to what target/ actually carries;
  * correct a wrong status to what the package supports
    (addressed / partially-addressed / already-addressed / planned / not-applicable);
  * replace an unsupported claim with the true supported statement, or downgrade
    the row to `planned` with the exact steps when the package does not
    support it;
  * add a missing answer only when target/ supports it; otherwise mark it planned
    with the exact author steps;
  * make the letter and response_map.json agree.

WHAT YOU MAY NOT DO:
  * edit target/, previous_package/, concerns/, feedback/ or response_audit/;
  * edit the manuscript or claim a manuscript change that target/ does not carry;
  * invent a result, number, reviewer sentence, new-data file, or concern;
  * add a concern id that the repaired ledger does not carry.

If the audit found nothing to correct, copy the letter/map unchanged and write
ONE `no-change` row per audit id (an empty `rows` list is a FAILED repair: every
audit row must be accounted for).

WRITE:
  * response_repair/REPAIR_LEDGER.json:
    {{"round": {int(r)},
      "rows": [{{"id": "R1-1",
                 "audit_verdict": "confirmed|defective",
                 "verdict": "confirmed|rejected",
                 "action": "kept|corrected|no-change",
                 "reason": "...", "evidence": "..."}}],
      "counts": {{"input": N, "kept": N, "corrected": N, "rejected": N}},
      "residual": "<defects you could not repair, or empty>"}}
    ONE row per audit id.
  * response_repair/REPAIR_LOG.md — the human-readable record, including every
    rejected audit row, the correction applied, and any residual defect the round
    decision must report.

{marker_root_rule()}
Write `_pipeline_done.json` (JSON: stage "response", run_id "{sb.name}",
round {int(r)}, status "complete") as the very LAST step (stage "response" is the
deliverable's contract; this run is its repair), AFTER the pre-flight below.
{write_post_self_audit_block("response_repair")}

{selfcheck_block("response_repair", sb.name, int(r), sb)}
""", [], "response_repair", execution_profile)


def materialize_response_repair(ctx: Ctx, r: int) -> dict:
    rid = rid_response_repair(r)
    resp_rec = _require_done(ctx, rid_response(r),
                             "the response repair edits the response deliverable")
    aud_rec = _require_done(ctx, rid_response_audit(r),
                            "the response repair consumes the independent response audit")
    src = ctx.sandbox_of(resp_rec)
    sb = ctx.runs_dir / rid
    sb.mkdir(parents=True, exist_ok=True)
    for name in ("target", "previous_package", "concerns", "feedback", "response_plan"):
        if (src / name).is_dir():
            ensure_copy(src / name, sb / name)
    ensure_copy(src / "response", sb / "response")
    ensure_copy(src / "response", sb / "response_prerepair")
    ensure_copy(ctx.sandbox_of(aud_rec) / RESPONSE_AUDIT_DIRNAME,
                sb / RESPONSE_AUDIT_DIRNAME)
    safe_mkdir(sb / RESPONSE_REPAIR_DIRNAME)
    note = prior_failure_block(ctx.run(rid) or {}, sb) if ctx.run(rid) else PRIOR_FAILURE_NONE
    prompt = sb / "PROMPT.md"
    if not prompt.is_file():
        _copy_session_tools(sb)
        write_text_atomic(prompt,
                          ensure_external_content_rule(
                              with_prior_failure(
                                  response_repair_prompt(
                                      ctx, sb, r, "the final package",
                                      execution_profile=execution_profile_of(ctx)), note)
                              + shared_blocks()))
    rec = ctx.register(rid, "response_repair", r, f"runs/{rid}",
                       upstream_run_id=rid_response_audit(r))
    # Bind the repaired bytes to the response corpus this pass consumed (F085).
    rec["response_corpus_digest"] = hash_manifest(sb / "response")
    rec["inputs_manifest"] = {}
    for name in ("target", "previous_package", "feedback", "response_plan",
                 "response_audit", "response_prerepair"):
        if (sb / name).is_dir():
            rec["inputs_manifest"][name] = hash_manifest(sb / name,
                                                         follow_dir_links=True)
    if (sb / "concerns").is_dir():
        rec["inputs_manifest"]["concerns"] = hash_manifest(sb / "concerns")
    return rec


def response_repair_ledger_problems(sb: Path, audit, ledger_ids) -> list:
    errs = []
    path = sb / RESPONSE_REPAIR_LEDGER_REL
    if not path.is_file():
        return [f"{RESPONSE_REPAIR_LEDGER_REL} is missing: the repair's per-row verdicts are "
                f"the record a different session re-checks"]
    doc = read_json(path, revive=False, lenient=True)
    if not isinstance(doc, dict):
        return [f"{RESPONSE_REPAIR_LEDGER_REL} does not parse as a JSON object"]
    _raw_rows, _rows_bad = _list_member(doc, "rows", RESPONSE_REPAIR_LEDGER_REL)
    if _rows_bad:
        return [_rows_bad]
    rows = [r for r in _raw_rows if isinstance(r, dict)]
    audit_rows = _rows_by_id((audit or {}).get("rows") if isinstance(audit, dict) else [])
    errs.extend(_repair_counts_problems(
        doc, rows, RESPONSE_REPAIR_LEDGER_REL,
        ("input", "kept", "corrected", "rejected")))
    got = [str(r.get("id") or "") for r in rows]
    want = list(audit_rows)
    dups = sorted({x for x in got if x and got.count(x) > 1})
    if dups:
        errs.append(f"{RESPONSE_REPAIR_LEDGER_REL}: id(s) appear more than once: "
                    f"{', '.join(dups[:6])}")
    missing = sorted(set(want) - set(got))
    extra = sorted(set(got) - set(want))
    if missing:
        errs.append(f"{RESPONSE_REPAIR_LEDGER_REL} does not account for {len(missing)} audit "
                    f"row(s): {', '.join(missing[:6])}")
    if extra:
        errs.append(f"{RESPONSE_REPAIR_LEDGER_REL} names {len(extra)} row(s) the audit never "
                    f"disposed: {', '.join(extra[:6])}")
    for row in rows:
        cid = str(row.get("id") or "")
        verdict = str(row.get("verdict") or "").strip()
        action = str(row.get("action") or "").strip()
        if verdict not in REPAIR_VERDICTS:
            errs.append(f"response repair row {cid!r}: verdict {verdict!r} must be "
                        f"confirmed/rejected")
        if action not in ("kept", "corrected", "no-change"):
            errs.append(f"response repair row {cid!r}: action {action!r} must be "
                        f"kept/corrected/no-change")
        if not _triage_reason_ok(row.get("reason")):
            errs.append(f"response repair row {cid!r}: `reason` is empty/filler")
        if not str(row.get("evidence") or "").strip():
            errs.append(f"response repair row {cid!r}: `evidence` is empty")
        if cid not in ledger_ids:
            errs.append(f"response repair row {cid!r}: not a repaired concern id")
        # The audit VALIDATOR accepts a padded verdict (it strips), so the
        # repair's comparison must strip both sides too or no repair row can
        # ever match `"defective "` (F24).
        av = str((audit_rows.get(cid) or {}).get("verdict") or "").strip()
        _recorded_av = str(row.get("audit_verdict") or "").strip()
        if cid in audit_rows and _recorded_av != av:
            # The repair's record of what the audit said must be true (F048).
            errs.append(f"response repair row {cid!r}: audit_verdict {_recorded_av!r} "
                        f"does not match the audit's verdict {av!r}")
        if verdict == "rejected" and action == "corrected":
            errs.append(f"response repair row {cid!r}: a rejected audit row cannot also be "
                        f"corrected")
        if action == "corrected" and av != "defective":
            errs.append(f"response repair row {cid!r}: 'corrected' needs a DEFECTIVE audit "
                        f"row (the audit found no defect here)")
        if av == "defective" and verdict == "confirmed" and action in ("kept", "no-change"):
            errs.append(f"response repair row {cid!r}: the audit found a defect and the repair "
                        f"confirmed it; record `corrected` (or reject the audit row)")
        if av == "defective" and verdict == "confirmed" and action == "corrected":
            # `corrected` must actually apply the AUDITED replacement to THIS
            # row: merely appending the replacement sentence somewhere in the
            # letter left the audited wrong claim in place and shipped it
            # (F011). Bind wrong->correct per field of the row's block/map row.
            _defs = _defect_rows((audit_rows.get(cid) or {}).get("defects"))
            _letter = read_text_bounded(sb / "response" / "RESPONSE_TO_REVIEWERS.md") or ""
            _pre_letter = read_text_bounded(
                sb / "response_prerepair" / "RESPONSE_TO_REVIEWERS.md") or ""
            _map_meta, _map_rows = _response_map_doc(sb / "response" / "response_map.json")
            _pre_meta, _pre_map_rows = _response_map_doc(
                sb / "response_prerepair" / "response_map.json")
            _pre_head, _pre_blocks = _response_letter_parts(_pre_letter)
            _head, _blocks = _response_letter_parts(_letter)

            def _row_fields(block, map_row):
                fields = {}
                for m in re.finditer(r"(?m)^\s*\*\*([^*\n]+):\*\*\s*(.*)$",
                                     str(block or "")):
                    fields[m.group(1).strip().lower()] = m.group(2)
                for k, v in (map_row or {}).items():
                    if isinstance(v, str):
                        fields["map:" + str(k)] = v
                return fields

            _before = _row_fields("\n".join(_pre_blocks.get(cid) or []),
                                  _pre_map_rows.get(cid) or {})
            _after = _row_fields("\n".join(_blocks.get(cid) or []),
                                 _map_rows.get(cid) or {})
            _after_flat = "\n".join(_after.values())
            for _d in _defs:
                _wrong = str(_d.get("wrong") or "").strip()
                _correct = str(_d.get("correct") or "").strip()
                if not _correct:
                    continue
                if _wrong and _wrong == _correct:
                    errs.append(
                        f"response repair row {cid!r}: the audit defect has identical "
                        f"wrong/correct values: a defect must describe a change")
                    break
                if _wrong:
                    _applied = any(
                        _wrong in _before.get(_k, "")
                        and _correct in _after.get(_k, "")
                        and _wrong not in _after.get(_k, "")
                        for _k in set(_before) | set(_after))
                    if not _applied:
                        # A restructured block may move the text between fields;
                        # the row as a whole still has to lose the wrong value.
                        _applied = (_correct in _after_flat
                                    and _wrong not in _after_flat)
                    if not _applied:
                        if _wrong in _after_flat:
                            errs.append(
                                f"response repair row {cid!r}: the audited wrong claim "
                                f"{_wrong!r} is still present: a no-op or an unrelated "
                                f"rewrite does not bind the audit")
                        else:
                            errs.append(
                                f"response repair row {cid!r}: the audit's replacement "
                                f"{_correct!r} is not present in the repaired response "
                                f"(this row's block/map row): a no-op or an unrelated "
                                f"rewrite does not bind the audit")
                        break
                elif _correct not in _after_flat:
                    errs.append(
                        f"response repair row {cid!r}: the audit's replacement "
                        f"{_correct!r} is not present in this row's repaired block/map "
                        f"row: a no-op or an unrelated rewrite does not bind the audit")
                    break
    return errs


def _response_letter_parts(letter: str):
    """(header, {concern id: [block, ...]}) from a response letter.

    A `## <id>` line inside a fenced code sample is CONTENT, not a concern
    heading, and every block keeps its fenced bytes. The repair bound below
    compares the FULL block: the old helper deleted fenced content from both
    sides, so a changed command/sample in a row the ledger did not mark
    `corrected` was invisible (R04-20261126).
    """
    text = str(letter or "")
    boundaries = []
    fence = None
    for lm in re.finditer(r"(?m)^.*$", text):
        # `.` matches the `\r` of a CRLF file, and `$` only asserts before the
        # `\n`; without stripping it a closing fence `"```\r"` never matched and
        # the fence stayed open, folding every later block into this one.
        line = lm.group(0).rstrip("\r")
        m = re.match(r"[ \t]*(`{3,}|~{3,})", line)
        if fence is None:
            if m:
                fence = m.group(1)
            else:
                hm = re.match(r"##\s+", line)
                if hm:
                    # Keep the `## <id>` payload: the block starts right after
                    # the `## ` prefix, exactly as the old re.split did.
                    boundaries.append((lm.start(), lm.start() + hm.end()))
        else:
            close = re.fullmatch(r"[ \t]*(`{3,}|~{3,})[ \t]*", line)
            if (close and close.group(1)[0] == fence[0]
                    and len(close.group(1)) >= len(fence)):
                fence = None
    header = (text[:boundaries[0][0]] if boundaries else text).strip()
    blocks = {}
    for i, (_start, body_start) in enumerate(boundaries):
        end = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(text)
        part = text[body_start:end].strip()
        m = re.match(r"([A-Za-z0-9_.\-]+)", part)
        if m is None:
            continue
        blocks.setdefault(m.group(1), []).append(part)
    return header, blocks


def _response_map_doc(path: Path):
    data = read_json(path, revive=False, lenient=True)
    if not isinstance(data, dict):
        return {}, {}
    rows = {}
    _raw_rows = data.get("rows")
    for row in (_raw_rows if isinstance(_raw_rows, list) else []):
        if isinstance(row, dict):
            rows[str(row.get("id") or "")] = row
    meta = {k: v for k, v in data.items() if k != "rows"}
    return meta, rows


def response_repair_scope_problems(sb: Path, ledger_rows) -> list:
    """Changed response bytes must belong to a `corrected` repair row.

    The old postcheck compared `response/` to `response_prerepair/` only when
    NO row was marked `corrected`, so one corrected row licensed any rewrite of
    any other concern block, including a new claim (F01-20261126). The repair is
    bounded: compare every block and map row, and require each difference to be
    a row the ledger recorded as corrected.
    """
    pre = sb / "response_prerepair"
    if not pre.is_dir():
        return []
    corrected = {str(r.get("id") or "") for r in (ledger_rows or [])
                 if isinstance(r, dict)
                 and str(r.get("action") or "") == "corrected"}
    problems = []
    before_md = read_text_bounded(pre / "RESPONSE_TO_REVIEWERS.md")
    after_md = read_text_bounded(sb / "response" / "RESPONSE_TO_REVIEWERS.md")
    if before_md is None:
        problems.append("the pre-repair response letter is missing or unreadable; "
                        "its scope cannot be verified")
    if after_md is None:
        problems.append("the repaired response letter is missing or unreadable; "
                        "its scope cannot be verified")
    if before_md is None or after_md is None:
        return problems
    before_head, before_blocks = _response_letter_parts(before_md)
    after_head, after_blocks = _response_letter_parts(after_md)
    if before_head != after_head:
        problems.append("the repaired response letter changed text outside its concern "
                        "blocks: a bounded repair may edit only the rows the audit confirmed")
    for cid in sorted(set(before_blocks) | set(after_blocks)):
        before = "\n".join(before_blocks.get(cid) or [])
        after = "\n".join(after_blocks.get(cid) or [])
        if before == after:
            continue
        if cid not in corrected:
            problems.append(f"the repaired response letter changed concern block {cid!r}, "
                            f"but the repair ledger does not record that row as `corrected`: "
                            f"a bounded repair may not rewrite another row")
    before_meta, before_rows = _response_map_doc(pre / "response_map.json")
    after_meta, after_rows = _response_map_doc(sb / "response" / "response_map.json")
    if before_meta != after_meta:
        problems.append("the repaired response map changed fields outside its rows: a "
                        "bounded repair may edit only the rows the audit confirmed")
    for cid in sorted(set(before_rows) | set(after_rows)):
        if before_rows.get(cid) != after_rows.get(cid) and cid not in corrected:
            problems.append(f"the repaired response map changed row {cid!r}, but the "
                            f"repair ledger does not record that row as `corrected`: a "
                            f"bounded repair may not rewrite another row")
    for cid in sorted(corrected):
        # A `corrected` row must CHANGE its own block/row: recording the action
        # while leaving the deliverable byte-identical is a no-op, not a repair.
        _b = "\n".join(before_blocks.get(cid) or [])
        _a = "\n".join(after_blocks.get(cid) or [])
        if _b == _a and before_rows.get(cid) == after_rows.get(cid):
            problems.append(f"the repair ledger records row {cid!r} as `corrected`, but its "
                            f"response block and map row are byte-identical to the pre-repair "
                            f"bytes: a no-op is not a correction")
    return problems


def postcheck_response_repair(ctx: Ctx, rec: dict):
    sb = ctx.sandbox_of(rec)
    errs, warns = [], []
    marker = marker_json(sb, rec["kind"])
    _marker_checks(rec, marker, "response", errs, warns, sb=sb)
    errs.extend(structured_output_problems(ctx, rec))
    warns.extend(inherited_structured_output_notes(ctx, rec))
    # Re-run the response deliverable's OWN postcheck on the repaired bytes.
    resp_rec = ctx.run(rid_response(rec.get("round")))
    if resp_rec is None:
        errs.append("the response repair cannot find the response run it repairs")
    else:
        _shadow = dict(resp_rec)
        _shadow["id"] = rec["id"]
        _shadow["kind"] = "response"
        # `sandbox_of()` reads the RECORD's path, not its id: without this the
        # shadow still points at the response sandbox and re-checks the wrong
        # marker/letter.
        _shadow["sandbox"] = rec.get("sandbox")
        _ok, rerrs, rwarns, _ = postcheck_response(ctx, _shadow)
        errs.extend(rerrs)
        warns.extend(rwarns)
    aud_rec = ctx.run(rid_response_audit(rec.get("round")))
    ledger = journal_concern_ledger(_journal_concern_source(ctx, rec.get("round")))
    ledger_ids = {str(c.get("id")) for c in (ledger.get("concerns") or [])
                  if isinstance(c, dict)}
    if aud_rec is None:
        errs.append("the response repair postcheck cannot find the audit run it consumed")
    else:
        audit = read_json(ctx.sandbox_of(aud_rec) / RESPONSE_AUDIT_JSON_REL,
                          revive=False, lenient=True)
        if not isinstance(audit, dict):
            # Same failure mode as the concern repair's gate (F77).
            errs.append(f"{RESPONSE_AUDIT_JSON_REL} is missing or unreadable in the audit "
                        f"run's sandbox; the repair ledger cannot be re-validated")
        errs.extend(response_repair_ledger_problems(sb, audit, ledger_ids))
        _doc = read_json(sb / RESPONSE_REPAIR_LEDGER_REL, revive=False, lenient=True) or {}
        if not isinstance(_doc, dict):
            # `response_repair_ledger_problems` has already reported the malformed
            # ledger; the scope check must not crash on the same document.
            _doc = {}
        _rows = [r for r in _list_member(_doc, "rows",
                                          RESPONSE_REPAIR_LEDGER_REL)[0]
                 if isinstance(r, dict)]
        _actions = {str(r.get("action") or "") for r in _rows}
        if _rows and not (_actions & {"corrected"}) \
                and (sb / "response_prerepair").is_dir():
            if hash_manifest(sb / "response") != hash_manifest(sb / "response_prerepair"):
                errs.append("the response repair ledger records no correction, but response/ "
                            "was changed: a no-change/rejected run must leave the deliverable "
                            "byte-identical")
        # Per-block/map-row bounding: a corrected row licenses only ITS OWN
        # change, never a rewrite of another concern (F01-20261126).
        errs.extend(response_repair_scope_problems(sb, _rows))
    if not (sb / RESPONSE_REPAIR_LOG_REL).is_file():
        warns.append(f"{RESPONSE_REPAIR_LOG_REL} is missing")
    _ledger = read_json(sb / RESPONSE_REPAIR_LEDGER_REL, revive=False, lenient=True) or {}
    _residual = _ledger.get("residual") if isinstance(_ledger, dict) else None
    _has_residual = isinstance(_residual, str) and bool(_residual.strip()) \
        and _residual.strip().lower() not in ("none", "empty", "no residual", "n/a")
    if _has_residual:
        # The prompt REQUIRES the ledger to record a defect the repair could not
        # fix; turning that honest disclosure into a hard error made the only
        # passing shape an omission (F056). Record it for the round decision.
        warns.append(f"{RESPONSE_REPAIR_LEDGER_REL} reports an unresolved residual: "
                     f"{_residual.strip()[:240]}")
    else:
        # The inverse is not silent either: a rejected audit row that leaves a
        # confirmed defect unrepaired must say so, or the defect vanishes from
        # the round record.
        try:
            _aud = read_json(ctx.sandbox_of(aud_rec) / RESPONSE_AUDIT_JSON_REL,
                             revive=False, lenient=True) if aud_rec is not None else {}
            _aud_rows_raw, _aud_rows_bad = _list_member(
                _aud, "rows", RESPONSE_AUDIT_JSON_REL)
            if _aud_rows_bad:
                errs.append(_aud_rows_bad)
            _aud_rows = {str(r.get("id") or ""): r
                         for r in _aud_rows_raw
                         if isinstance(r, dict)}
        except OSError:
            _aud_rows = {}
        _silent = []
        for _r in _list_member(_ledger, "rows", RESPONSE_REPAIR_LEDGER_REL)[0]:
            if not isinstance(_r, dict):
                continue
            _rid = str(_r.get("id") or "")
            _row_audit = _aud_rows.get(_rid) or {}
            if str(_r.get("verdict") or "").strip() == "rejected" \
                    and str(_r.get("action") or "").strip() != "corrected" \
                    and str(_row_audit.get("verdict") or "").strip() == "defective":
                _silent.append(_rid)
        if _silent:
            warns.append(
                f"{RESPONSE_REPAIR_LEDGER_REL} rejects {len(_silent)} audit row(s) that "
                f"found a defect but records no `residual`: "
                f"{', '.join(_silent[:6])} -- the round decision cannot see an "
                f"unrepaired defect nobody recorded")
    errs.extend(input_mismatches(ctx, rec))
    return (not errs), errs, warns, None


# ---------------------------------------------------------------------
# PROMPT BLOCK: the revision audit's scoped variant
# ---------------------------------------------------------------------

def journal_revision_audit_block(ctx: Ctx) -> str:
    """The block appended to REVISION AUDIT in a major/minor revision.

    The revision audit keeps its own object (the revision's delta); this block
    tells it that the frozen findings are the REPAIRED human concerns and that
    the scope guard, not a general review, defines the allowed edits.
    """
    return """

=== CONCERN-SCOPED REVISION AUDIT (major/minor) ===
The frozen findings in `guided_review/findings.json` are the REPAIRED HUMAN
reviewer concerns (check `JF`, with a `concern` id). This revision may change the
manuscript ONLY where one of those concerns requires it.
  * Audit the revision's own delta, not the submission: no re-review, no
    discovery hunt, no new finding.
  * Every changed file and hunk must be authorized by a surviving concern's
    finding. An edit no concern requires is a defect row (the bounded repair
    reverts or records it); the scoped scope guard is re-run after the repair.
  * A concern whose finding says `resolvable` must be genuinely fixed in
    `revised/`, not merely mentioned in the ledger or a manual item.
  * A `manual`/`unresolvable` concern must have a real manual row; inventing a
    result is a defect.
  * The response letter is a LATER stage; do not write it here.
"""


def run_response_deliverable_chain(ctx, r: int, response_dir: Path, ph: dict):
    """Run the response audit + repair as ordinary planned stages.

    Returns `(response_dir, ok, paused)`. The repair's sandbox becomes the
    response directory the journal-submission assembly reads, so the letter
    that ships is the repaired one. `ph` is the run_phase keyword payload the
    caller already built.
    """
    audit_id, repair_id = rid_response_audit(r), rid_response_repair(r)
    source_inputs = {
        name: hash_manifest(response_dir / name, follow_dir_links=True)
        for name in ("response", "target", "previous_package", "feedback", "concerns",
                     "response_plan")
        if (response_dir / name).is_dir()
    }
    source_inputs["admitted_ledger"] = journal_concern_ledger(_journal_concern_source(ctx, r))
    for kind, rid, materialize in (("audit", audit_id, materialize_response_audit),
                                   ("repair", repair_id, materialize_response_repair)):
        inputs = dict(source_inputs)
        if kind == "repair":
            audit = _require_done(ctx, audit_id, "response repair needs its audit")
            _resp_audit = audit.get("response_audit")
            if isinstance(_resp_audit, dict) and _resp_audit.get("defective") == 0:
                repair = ctx.run(repair_id)
                if repair is not None and repair.get("status") != "skipped":
                    repair.update(status="skipped", last_error="response audit found no defects")
                    ctx.save_state()
                return response_dir, True, False
            inputs["audit"] = hash_manifest(ctx.sandbox_of(audit) / RESPONSE_AUDIT_DIRNAME)
        rec = ctx.run(rid)
        if (rec is not None and rec.get("status") == "done"
                and rec.get("response_chain_inputs") == inputs
                and not input_mismatches(ctx, rec)
                and rec.get("response_chain_output") == hash_manifest(
                    ctx.sandbox_of(rec) / (RESPONSE_AUDIT_DIRNAME if kind == "audit" else "response")
                )):
            continue
        if rec is None:
            rec = materialize(ctx, r)
        else:
            rebuild_sandbox(ctx, rec)
            rec["status"] = "pending"
        rec["response_chain_inputs"] = inputs
        ok, paused = run_phase(ctx, [rid], label=f"journal response {kind}", **ph)
        if not ok:
            return response_dir, False, paused
        rec = ctx.run(rid)
        rec["response_chain_output"] = hash_manifest(
            ctx.sandbox_of(rec) / (RESPONSE_AUDIT_DIRNAME if kind == "audit" else "response"))
        ctx.save_state()
    response_dir = ctx.sandbox_of(ctx.run(repair_id))
    return response_dir, True, False


# ---------------------------------------------------------------------
# REGISTRATION
# ---------------------------------------------------------------------

# The five journal audit/repair/draft runs are ordinary stages too: the
# pre-flight (`sandbox_selfcheck`) and the misplaced-deliverable rescue read
# this table, so their required/expected deliverables must be listed here.
STAGE_DELIVERABLES.update({
    "concern_audit": {
        "required": (CONCERN_AUDIT_JSON_REL, CONCERN_AUDIT_UNRESOLVED_REL),
        "expected": (CONCERN_AUDIT_MD_REL, CONCERN_AUDIT_COVERAGE_REL)},
    "concern_repair": {
        "required": (CONCERN_REPAIR_LEDGER_REL,),
        "expected": (CONCERN_REPAIR_LOG_REL,)},
    "response_draft": {
        "required": (JOURNAL_RESPONSE_MD_REL, JOURNAL_RESPONSE_MAP_REL),
        "expected": ()},
    "response_audit": {
        "required": (RESPONSE_AUDIT_JSON_REL, RESPONSE_AUDIT_UNRESOLVED_REL),
        "expected": (RESPONSE_AUDIT_MD_REL, RESPONSE_AUDIT_COVERAGE_REL)},
    "response_repair": {
        "required": (RESPONSE_REPAIR_LEDGER_REL,),
        "expected": (RESPONSE_REPAIR_LOG_REL,)},
})
POSTCHECK_HANDLERS.update({
    "response_draft": postcheck_response_draft,
    "concern_audit": postcheck_concern_audit,
    "concern_repair": postcheck_concern_repair,
    "response_audit": postcheck_response_audit,
    "response_repair": postcheck_response_repair,
})
REBUILD_HANDLERS.update({
    "response_draft": lambda ctx, rec: materialize_response_draft(ctx, int(rec["round"])),
    "concern_audit": lambda ctx, rec: materialize_concern_audit(ctx, int(rec["round"])),
    "concern_repair": lambda ctx, rec: materialize_concern_repair(ctx, int(rec["round"])),
    "response_audit": lambda ctx, rec: materialize_response_audit(ctx, int(rec["round"])),
    "response_repair": lambda ctx, rec: materialize_response_repair(ctx, int(rec["round"])),
})
STRUCTURED_OUTPUT_JSON.update({
    "response_draft": ("_pipeline_done.json", JOURNAL_RESPONSE_MAP_REL),
    "concern_audit": ("_pipeline_done.json", CONCERN_AUDIT_JSON_REL),
    "concern_repair": ("_pipeline_done.json", CONCERN_REPAIR_LEDGER_REL),
    "response_audit": ("_pipeline_done.json", RESPONSE_AUDIT_JSON_REL),
    "response_repair": ("_pipeline_done.json", RESPONSE_REPAIR_LEDGER_REL),
})
STRUCTURED_OUTPUT_ROOTS.update({
    "response_draft": ("response",),
    "concern_audit": (CONCERN_AUDIT_DIRNAME,),
    "concern_repair": (CONCERN_REPAIR_DIRNAME,),
    "response_audit": (RESPONSE_AUDIT_DIRNAME,),
    "response_repair": (RESPONSE_REPAIR_DIRNAME,),
})


# ---- Shared ctx-free response pre-flight (moved from p07 to keep it under the
# 10,000-line limit); p27 calls it, p07's postcheck shares the rules. ----
def response_local_problems(sb: Path, target: Path = None) -> list:
    """The ctx-free half of `postcheck_response`, shared with the pre-flight.

    These are the detectors that need only the sandbox: the letter's per-concern
    `## <id>` block, the `**Comment:**` presence, the map's status/response
    contract, and the letter's `**Changes:**` binding to map entries whose files
    exist in the package. The postcheck adds the concern ledger's verbatim quote,
    the already-addressed rule and the before/after span check, which need the
    concern run's state (F184).

    The ctx-free rules below are SHARED with the postcheck (F057): a
    status:'addressed' row that cites no change, or a change into code/, an
    evidence area, bookkeeping or a README, used to pass the pre-flight and then
    fail the postcheck. the top-level `code/` area is NEVER submission content (the path-prefix
    policy is the one rule), so a code citation cannot pass.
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
    if data.get("rows") is not None and not isinstance(data.get("rows"), list):
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} `rows` is not a list of rows")
        return errs
    rows = [x for x in (data.get("rows") or []) if isinstance(x, dict)]
    if not rows:
        # The authoritative postcheck already rejects a map that covers 0
        # concerns ("covers 0 concern(s)"); the pre-flight accepted it and told
        # the session its paperwork was ready.
        errs.append(f"{JOURNAL_RESPONSE_MAP_REL} carries no rows: one row per concern is "
                    f"required")
        return errs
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
        if not cid:
            # Every per-row check below is guarded by `if cid`, so an id-less
            # row used to pass silently while covering no concern.
            errs.append(f"{JOURNAL_RESPONSE_MAP_REL} carries a row with no `id`: every row "
                        f"must name its concern")
            continue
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
        _raw_changes = row.get("changes")
        changes = [c for c in (_raw_changes if isinstance(_raw_changes, list) else [])
                   if isinstance(c, dict)]
        new_data = response_new_data_paths(row.get("new_data"))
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
        if status in ("addressed", "partially-addressed") and not changes and not new_data:
            # Parity with postcheck_response: a claimed repair must cite one
            # (F057).
            errs.append(f"response row {cid!r}: status {status!r} claims work done but cites "
                        f"no change and no new data file")
        if status == "planned" and (letter_changes.get(cid) or []):
            errs.append(f"response {cid!r}: the letter lists completed `**Changes:**` although "
                        f"the row status is 'planned' (a planned answer claims nothing done)")
        for c in changes:
            f = str(c.get("file") or "").strip()
            operation = str(c.get("operation") or "edit").strip().lower()
            if operation not in ("edit", "remove"):
                errs.append(f"response row {cid!r}: change operation {operation!r} is not "
                            f"`edit` or `remove`")
            if not f:
                errs.append(f"response row {cid!r}: a change entry names no file")
            elif is_code_rel(f):
                errs.append(f"response row {cid!r}: change file {f!r} points into {CODE_DIR}/, "
                            f"which is never submitted: cite a submission document, or describe "
                            f"the code change in the response text instead")
            elif (is_evidence_rel(f) or _is_aux_doc(Path(f).name)
                  or is_bookkeeping_name(Path(f).name)
                  or "work" in Path(f).parts[:-1]):
                errs.append(f"response row {cid!r}: change file {f!r} is not a submission "
                            f"document (bookkeeping/auxiliary/evidence files never ship)")
            elif is_non_submitted_readme_name(Path(f).name):
                errs.append(f"response row {cid!r}: change file {f!r} is a README*.md/"
                            f"README*.txt file, which is never submitted: cite a submission "
                            f"document")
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
            if is_code_rel(f):
                errs.append(f"response row {cid!r}: new-data file {f!r} points into "
                            f"{CODE_DIR}/, which is never submitted: cite a submission "
                            f"document")
            elif is_evidence_rel(f) or is_bookkeeping_name(Path(f).name) \
                    or "work" in Path(f).parts[:-1]:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not a submission "
                            f"document (bookkeeping/evidence files never ship)")
            elif is_non_submitted_readme_name(Path(f).name):
                errs.append(f"response row {cid!r}: new-data file {f!r} is a README*.md/"
                            f"README*.txt file, which is never submitted")
            elif Path(f).is_absolute() or ".." in Path(f).parts:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not a "
                            f"package-relative path")
            elif not (target / f).is_file():
                errs.append(f"response row {cid!r}: new-data file {f!r} does not exist in "
                            f"the package")
            elif declared and f not in declared:
                errs.append(f"response row {cid!r}: new-data file {f!r} is not in the "
                            f"package's DECLARED submitted set")
    return errs


# ---- PKG-15 pooled-table scan (moved from p12 to keep it under 10,000 lines) ----
def scan_pooled_table_mismatches(root: Path, limit: int = 24) -> list:
    """PKG-15: a pooled statistics table computed on fewer units than it claims."""
    root = Path(root)
    rows = []
    gaps = []
    for p in sorted(_iter_tree_files(root)):
        if not p.is_file() or p.suffix.lower() != ".tsv":
            continue
        # Select by the table's own name/header semantics, not a CopyNumBench
        # token: `stats_pooled.tsv` is the same deposited table (F051). The
        # `*units*` sibling is the comparison SOURCE, not a pooled subject.
        if "pooled" not in p.name.lower() or "units" in p.name.lower():
            continue
        # Only the POOLED section is comparable with the pooled units table: a
        # per-panel table (e.g. `..._mcb_perpanel.tsv`) legitimately tests that
        # panel's own units, so comparing it with the pooled set would flag a
        # correct table.
        if "pooled" not in p.name.lower():
            continue
        header, body = _read_delimited_table(p, gaps=gaps)
        if not header:
            continue
        # A capitalised export (`Method`/`N_units`/`Mean`) is the same table:
        # the exact-lowercase membership test skipped it with no gap (F094).
        bare = [h.strip().lower() for h in header]
        if not {"method", "n_units", "mean"}.issubset(bare):
            # It is a `*mcb*pooled*.tsv` this check cannot read: record the
            # unexamined input instead of reporting the pooled section clean.
            gaps.append(f"{p.relative_to(root).as_posix()}: header lacks "
                        f"method/n_units/mean ({', '.join(str(h).strip() for h in header[:8])})")
            continue
        header = bare
        mi, ni, avi = header.index("method"), header.index("n_units"), header.index("mean")
        units = {}
        table_tokens = set(re.findall(
            r"[a-z0-9]+", re.sub(r"\.tsv$", "", p.name.lower())))

        def units_match(q: Path) -> tuple:
            q_tokens = set(re.findall(
                r"[a-z0-9]+", re.sub(r"\.tsv$", "", q.name.lower())))
            return (
                ("pooled" in q_tokens) == ("pooled" in table_tokens),
                len(table_tokens & q_tokens),
                -len(q.name),
            )

        candidates = sorted((q for q in p.parent.glob("*units*.tsv") if q != p),
                            key=units_match, reverse=True)
        for q in candidates:
            units = _pooled_units_by_method(q, gaps=gaps)
            if units:
                units_file = q
                break
        if not units:
            # The sibling units table(s) exist but none yielded a usable method
            # (no method/value column, unreadable, or every row malformed): the
            # comparison never ran, so name it -- unless `_pooled_units_by_method`
            # already recorded the specific unusable row (F030/F034).
            if candidates and not any(q.name in g for q in candidates for g in gaps):
                gaps.append(f"{p.relative_to(root).as_posix()}: no sibling *units*.tsv "
                            f"carried the per-method or per-unit shape (checked "
                            f"{', '.join(q.name for q in candidates[:3])})")
            continue
        caption = ""
        caption_files = [p.with_suffix(ext) for ext in (".tex", ".ltx", ".md")]
        # The generated .tex of a deposited table often carries a longer stem
        # (`bench-results-...ploidy-plots.pooled.stats.mcb.tex`); take the
        # directory's pooled MCB source when the same-stem file is absent.
        if not any(c.is_file() for c in caption_files):
            # The generated .tex may sit one level up (the copy that ships the
            # table) as well as beside the table -- but only INSIDE the package
            # root: p.parent.parent of a root-level table is the run directory,
            # and an unrelated .tex there must never become this table's caption
            # (F229).
            _root_r = root.resolve()
            for d in (p.parent, p.parent.parent):
                try:
                    d.resolve().relative_to(_root_r)
                except (OSError, ValueError):
                    continue
                caption_files = [q for q in sorted(d.glob("*.tex"))
                                 if "pooled" in q.name.lower()][:1]
                if caption_files:
                    break
        for ext in (".tex", ".ltx", ".md"):
            cq = p.with_suffix(ext)
            if not cq.is_file():
                # The fallback list only helps the .tex branch, and an entry
                # that does not exist must not shadow the .ltx/.md file that
                # DOES: selecting it made the read fail and broke the loop
                # before the real caption was reached.
                if ext != ".tex":
                    continue
                cq = next((c for c in caption_files if c.is_file()), None)
                if cq is None:
                    continue
            try:
                caption = _pooled_table_caption(cq)
            except OSError:
                continue
            break
        for r in body:
            if len(r) <= max(mi, ni, avi):
                # A truncated row was dropped silently, so a pooled table whose
                # only rows are short came back as an empty list -- which reads
                # as "PKG-15 ran and found nothing" (F03). Name the unexamined
                # row instead.
                gaps.append(f"{p.relative_to(root).as_posix()}: a row has no "
                            f"method/n_units/mean cell ({len(r)} column(s)); it was "
                            f"NOT compared")
                continue
            method = str(r[mi]).strip()
            if method not in units:
                # The units table named this method but its row was unusable
                # (malformed/zero n_units or value); `_pooled_units_by_method`
                # already recorded the gap, so never report the table clean
                # silently (F034).
                if not any(method in _g and "NOT compared" in _g for _g in gaps):
                    gaps.append(f"{p.relative_to(root).as_posix()}: method {method!r} was "
                                f"NOT compared because its sibling units row is unusable")
                continue
            try:
                # Typographic minus (U+2212) is a legal minus in an exported
                # table: normalising it keeps the row comparable instead of
                # dropping it silently (F13).
                n_table = _pkg15_count_cell(r[ni])
                mean_table = float(str(r[avi]).strip().replace("\u2212", "-"))
            except ValueError:
                # Same rule as the units table above: an unreadable n/mean on
                # the POOLED side is a named coverage gap, never a clean scan
                # (F03).
                gaps.append(f"{p.relative_to(root).as_posix()}: method {method!r} was "
                            f"NOT compared: its n_units {str(r[ni]).strip()!r} or mean "
                            f"{str(r[avi]).strip()!r} is not numeric")
                continue
            n_units, mean_units = units[method]
            if n_table >= n_units and abs(mean_table - mean_units) <= max(
                    0.01, 0.005 * abs(mean_units)):
                continue
            cap_quote = ""
            if caption:
                parts = [s.strip() for s in re.split(r"(?<=[.;])\s+", caption) if s.strip()]
                pool_parts = [s for s in parts if re.search(r"(?i)\bpool", s)]
                cap_quote = " ".join(pool_parts or parts[:2])[:240]
            rows.append({
                "rule": "PKG-15", "severity": "high", "fix": "manual",
                "file": p.relative_to(root).as_posix(), "line": 1, "reference": method,
                "detail": (f"this table reports n = {n_table} and mean = {mean_table:g} for "
                           f"{method!r}, while its sibling {units_file.name} carries {n_units} "
                           f"pooled units for that method (mean {mean_units:g})"
                           + (f". Its caption says: \"{cap_quote}\"" if cap_quote else "")
                           + ". A 'pooled' section that uses fewer units than the pooled set "
                           f"changes the means and the ranking. If the reduction is the intended "
                           f"complete-block restriction (a test that needs every method on every "
                           f"unit), the caption and the mean column must SAY so and name the "
                           f"units they use; otherwise the table is computed on the wrong "
                           f"sample set. Two deposited surfaces of one analysis cannot describe "
                           f"different populations under the same word"),
            })
            if len(rows) >= limit:
                return _with_table_gaps(rows, gaps, "PKG-15", limit)
    return _with_table_gaps(rows, gaps, "PKG-15", limit)
