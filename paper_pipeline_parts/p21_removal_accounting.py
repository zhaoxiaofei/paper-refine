# -*- coding: utf-8 -*-
# Part 21/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
# Removal accounting and the soft-deletion unit filter.
#
# Split out of p06/p07 to keep every part under the 10,000-line limit. These
# helpers answer one question for a delivered package: which sentences that the
# base carried, or that a review finding quoted, are GONE? The content-edit
# policy uses that to accept the documented removable units; the revise
# postcheck uses it to refuse a ledger that reports a removed finding as
# `fixed`.
#
# No module docstring: every part is exec'd into the loader's own globals, and a
# string literal at a part's top would overwrite `paper_refine_pipeline.__doc__` (the
# round-plan documentation) with the part's.
from __future__ import annotations


def ledger_final_status_map(ledger, wanted=()) -> dict:
    """{finding id: final edit status} for a revision ledger.

    The final outcome is a SECOND column, distinct from the re-verification
    `verdict`. The removal accounting needs the outcome (did the package claim
    a repair?) rather than the verdict (was the finding confirmed?), so it
    reads this map instead of parsing `_ledger_verdict_map`'s combined form.
    The first non-empty status wins; a genuinely contradictory ledger is
    already reported by `revision_ledger_problems`.
    """
    want = {str(w).strip() for w in (wanted or ()) if str(w).strip()}
    out = {}

    def visit(node, depth: int, keyed_id: str = ""):
        if depth > LEDGER_SCAN_DEPTH:
            return
        if isinstance(node, dict):
            rid = ledger_row_id(node) or keyed_id
            final = _ledger_final_status(node)
            if final and (not want or rid in want):
                out.setdefault(rid, final)
            for key, value in node.items():
                if isinstance(value, (dict, list, tuple)):
                    visit(value, depth + 1,
                          key.strip() if isinstance(key, str) else "")
        elif isinstance(node, (list, tuple)):
            for item in node:
                if isinstance(item, (dict, list, tuple)):
                    # An id-keyed mapping whose value is a LIST
                    # (`{"F-1": [{"final_status": ...}]}`) must carry the key
                    # down, or the status is stored under "" (F047).
                    visit(item, depth + 1, keyed_id)

    visit(ledger, 0)
    return out


# Fully present means EVERY content token (F003): 0.95 let one value or
# negation token vanish from a long sentence and still count as a merge.
_CONTENT_UNIT_CONTAINED = 1.0
# Polarity is part of the statement (F002): `not`/`never` is a stopword for the
# similarity terms, so "was effective" was 100% contained by "was not
# effective". A merge must preserve the polarity of the unit it covers.
_CONTENT_NEGATION_RE = re.compile(
    r"(?i)\b(?:not|no|never|none|neither|nor|cannot|can['\u2019]t|won['\u2019]t|"
    r"isn['\u2019]t|aren['\u2019]t|wasn['\u2019]t|weren['\u2019]t|"
    r"doesn['\u2019]t|don['\u2019]t|didn['\u2019]t|failed|fails|failing|without|"
    r"unable|lacked|lacks|lacking|refused|refuses|prevented|prevents|absent)\b")


def _content_unit_contained(unit: dict, candidates: list,
                            floor: float = _CONTENT_UNIT_CONTAINED) -> bool:
    """Is every content token of `unit` inside ONE candidate sentence?

    The one-to-one matcher consumes a candidate for a single base unit, so a
    merge of two base sentences into one delivered sentence leaves the second
    base unit unmatched even though its content is fully present. This test
    rescues exactly that case (containment, not similarity) without rescuing a
    deleted sentence: a removed claim's content tokens are not all in one
    delivered sentence.

    Containment must not rescue a REVERSED claim: the polarity of the unit and
    the candidate must match (F002), and a two-token unit is a real short claim
    ("Samples froze."), not a fragment to skip (F050). Full containment is the
    documented contract (F003).
    """
    tokens = _content_tokens(unit)
    if len(tokens) < 2:
        return False
    polarity = bool(_CONTENT_NEGATION_RE.search(str(unit.get("text") or "")))
    for cand in candidates or ():
        cand_text = str(cand.get("text") or "")
        # Polarity belongs to the CLAUSE that carries the content, not to a
        # merged sentence: another sentence's negation used to flip the
        # candidate and defeat containment.
        clauses = [c for c in re.split(r"(?<=[.!?])\s+|\s*;\s*", cand_text) if c]
        matched = False
        for clause in clauses:
            clause_unit = {"tokens": re.findall(r"[0-9A-Za-z]+", clause.lower())}
            if len(tokens & _content_tokens(clause_unit)) / len(tokens) < floor:
                continue
            matched = True
            if bool(_CONTENT_NEGATION_RE.search(clause)) == polarity:
                return True
        if not matched:
            # The unit's tokens may be spread across clauses. Then EVERY clause
            # that carries one of them must agree with the unit's polarity: the
            # old whole-candidate fallback let an unrelated negation elsewhere
            # supply the polarity and rescue a reversed claim (F009).
            contributing = [c for c in clauses
                            if tokens & _content_tokens({"tokens": re.findall(
                                r"[0-9A-Za-z]+", c.lower())})]
            covered = set()
            for clause in contributing:
                covered |= tokens & _content_tokens({"tokens": re.findall(
                    r"[0-9A-Za-z]+", clause.lower())})
            if len(covered) / len(tokens) >= floor and contributing \
                    and all(bool(_CONTENT_NEGATION_RE.search(c)) == polarity
                            for c in contributing):
                return True
    return False


def soft_deletion_missing_units(missing, cand_units, exempt_removed=(),
                                allow_marker_delete: bool = True) -> list:
    """Drop the documented removable units from a base->package `missing` list.

    The one-to-one matcher consumes a candidate for a single base unit, so a
    duplicate's second copy and a merged sentence are still listed as
    `missing`; both are accepted by the soft-deletion policy. Everything else
    in the list is a claim removal and fails the attempt.

    The pipeline-removal exemptions are consumed one-to-one and are scoped to
    the document they were recorded for (F004): the raw list used to be
    re-applied by sentence text alone, so a removal in one document whitelisted
    the same sentence deleted from another, and the second identical copy in a
    document was re-exempted after the caller had already consumed it.
    A hand-off marker is exempt only where the author-to-complete policy
    requires its removal (F070).
    """
    _cand_norms = {u["norm"] for u in cand_units}
    exempt_document, exempt_text = _removal_exemption_counters(exempt_removed)
    kept = []
    for u in missing:
        if _removal_is_artifact(u["text"],
                                allow_marker_delete=allow_marker_delete):
            continue
        if u["norm"] in _cand_norms or _content_unit_contained(u, cand_units):
            continue
        doc_key = (u.get("document"), u["norm"])
        if exempt_document.get(doc_key, 0) > 0:
            exempt_document[doc_key] -= 1
            continue
        if exempt_text.get(u["norm"], 0) > 0:
            exempt_text[u["norm"]] -= 1
            continue
        kept.append(u)
    return kept


def deletion_row_fact_loss_problems(sandbox: Path, rows, full_by_ref=None) -> list:
    """Per-row backstop: an `OK — no fact is lost` row that DID lose a value.

    The revision audit's dispositions are the pipeline's own record of what a
    deletion cost. A row disposed `OK — <why no fact is lost>` while the value
    it carried appears nowhere in `revised/`'s own prose is a false record,
    whatever the revise stage was told. The compliant dispositions already
    exist: `fact removed — RP-xxx` (with a plan row) and `manual-required`.

    `full_by_ref` maps the seeded occurrence id to the FULL paragraph text: the
    table cell is display-truncated to a fixed budget, so checking only the
    visible cell would miss a value beyond the cut (a false negative).
    """
    package = Path(sandbox) / REVISED_DIR
    if not package.is_dir():
        return []
    skipped = []
    surviving = _fact_survival_keys(_content_unit_sentences(package, skipped=skipped))
    problems = []
    if skipped:
        # A surviving carrier in a `.doc`/`.rtf`/unreadable document is not
        # scanned, so "appears nowhere" is UNKNOWN, not a lost fact. Report the
        # coverage gap once instead of a false loss on every row.
        return [f"{REVISED_DIR}/ carries {len(skipped)} document(s) this scan could "
                f"not read ({', '.join(str(x) for x in skipped[:4])}); whether the "
                f"disposed facts survive there is UNKNOWN, so this gate cannot "
                f"assert a loss"]
    for row in rows or ():
        # The audit's disposition column is any of the accepted aliases
        # (`disposition`/`resolution`/`verdict`); reading only the literal
        # `disposition` key skipped every row of a table that used an alias
        # (F045).
        disposition = ""
        for key in DISPOSITION_COLUMNS:
            value = str(row.get(key) or "").strip()
            if value:
                disposition = value
                break
        if not re.match(r"(?i)^OK\s*[\u2014\u2013:-]", disposition):
            continue
        paragraph = str((full_by_ref or {}).get(str(row.get("#") or "").strip())
                        or row.get("paragraph") or "")
        lost = _fact_survival_lost_tokens(paragraph, surviving)
        if not lost:
            continue
        problems.append(
            f"row {str(row.get('#') or '?').strip()} is disposed "
            f"{disposition[:60]!r} but the value(s) {', '.join(sorted(set(lost)))} it carried "
            f"appear nowhere in {REVISED_DIR}/'s own prose: `OK — no fact is lost` is not "
            f"available for a deleted paragraph whose value has no surviving manuscript "
            f"carrier (a hand-off-only value is `manual-required`, not `OK`). Dispose it as "
            f"`fact removed — RP-xxx` (and add the row to REPAIR_PLAN.json), or as "
            f"`manual-required — <what the author must restore>`.")
    return problems


# A finding's evidence is a QUOTE of the base the reviewer read. The revision
# may delete that text -- insertions and deletions are the reviser's call -- but
# a deletion is a claim the package no longer carries, so it must be ACCOUNTED
# for: the finding is `manual-required`, never `fixed`, and the removed claim
# goes to the author's manual list. These patterns are the classes whose repair
# IS a removal (a workflow artifact that was never manuscript content); a
# deleted claim is not one of them.
_EVIDENCE_ARTIFACT_RE = re.compile(
    # A placeholder TOKEN is an artifact only when the unit IS a placeholder:
    # the token starts the unit (optionally bracketed/emphasised) and is
    # followed by end-of-unit or punctuation. Matching it ANYWHERE exempted a
    # real claim ("The XXX domain is required for binding.") from removal
    # accounting (F031). `[CITE]` is unambiguous and stays unanchored.
    r"(?im)^\s*(?:#{1,6}\s*)?[*_]*[\[(]?\s*"
    r"(?:TODO|TBD|FIXME|XXX|PLACEHOLDER)\s*[\])]?[*_]*\s*(?:[.:;,!?\u2014\u2013-]|$)"
    r"|\[CITE\]|\blorem\s+ipsum\b"
    r"|^\s*(?:#{1,6}\s*)?(?:instruction|prompt|system|user)\s*:"
    # The instruction patterns are ANCHORED at the sentence start: an
    # unanchored `\bimprove\s+the\s+tone\b`-style match exempted a real
    # methods sentence that happened to contain the words, hiding a removed
    # claim from the accounting gate. `INSERT` is not a documented placeholder
    # either (`insert` is an ordinary methods verb), so it is gone.
    r"|^\s*(?:output|return)\s+only\s+the\s+(?:revised|edited|rewritten)\b"
    r"|^\s*(?:please\s+)?(?:improve|revise|rewrite|expand|polish)\s+the\s+"
    r"(?:academic\s+)?(?:tone|text|paragraph)\b"
    # Planted prompt/instruction lines are workflow artifacts, not manuscript
    # content: the eval packages carried these forms and the soft-deletion gate
    # counted them as deleted claims.
    r"|^\s*as\s+an?\s+ai(?:\s+language)?\s+model\b"
    r"|^\s*\[/?INST\]"
    r"|^\s*</?system>"
    r"|^\s*do\s+not\s+mention\s+these\s+instructions\b"
    r"|^\s*(?:please\s+)?(?:rewrite|revise|improve|expand|polish)\s+"
    r"(?:the\s+)?(?:previous|above|following)\s+(?:paragraph|sentence|text)\b")

# How strongly a finding's evidence must match a BASE sentence before the gate
# treats it as a verbatim quote worth judging. The real deletions quote the base
# exactly (1.0); a partial quote, a composite "Results: ... vs 3.1: ..." row or
# a paraphrase scores far lower and is skipped, because a fuzzy base match
# cannot distinguish a corrected sentence from a deleted one.
_FINDING_QUOTE_MATCH = 0.90


_LOCATOR_EVIDENCE_RE = re.compile(
    r"(?i)^\s*(?:https?://\S+|doi:\s*\S+|10\.\d{4,9}/\S+)\s*$")


def _finding_evidence_units(finding_id: str, evidence: str) -> list:
    """The evidence quote as sentence units, keyed to a pseudo-document.

    Duplicate sentences inside one quote collapse to ONE unit: a finding about a
    duplicated sentence quotes the same sentence twice, and one surviving copy
    is the correct repair. The pseudo-document is unique per finding so the
    matcher's positional pass (same file+line slot) can never pair two evidence
    sentences with each other; presence is decided by the exact/fuzzy passes.
    """
    # A bare URL/DOI is a locator the finding asks to repair, not a quoted
    # sentence. Treating it as a removable content sentence made a corrected
    # reference locator (F-028: PubMed URL -> DOI) look like a removed claim.
    if _LOCATOR_EVIDENCE_RE.match(str(evidence or "").strip().rstrip(".,;")):
        return []
    units, seen = [], set()
    for index, sentence in enumerate(_content_sentence_parts(evidence)):
        text = _deleted_para_norm(sentence)
        if len(text) < _CONTENT_UNIT_MIN_CHARS:
            continue
        tokens = re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
        if len(tokens) < _CONTENT_UNIT_MIN_WORDS:
            continue
        norm = text.lower().strip()
        if norm in seen:
            continue
        seen.add(norm)
        units.append({"document": f"__finding__{finding_id}", "line": index,
                      "text": text, "norm": norm, "sentence_index": index,
                      "tokens": set(tokens)})
    return units


def _removal_is_artifact(text: str, exempt_removed=(),
                         allow_marker_delete: bool = True) -> bool:
    """Is this removed sentence one of the documented removable units?

    `allow_marker_delete` is false under `author_to_complete: document`, where a
    base hand-off marker must survive; the soft-deletion helper passes the
    stage's mode so a required marker is not exempted as an artifact (F070).
    """
    if (allow_marker_delete and _is_handoff_marker(text)) \
            or _EVIDENCE_ARTIFACT_RE.search(text):
        return True
    norm = _deleted_para_norm(text).lower()
    for item in exempt_removed or ():
        sentence = item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else item
        if norm and norm == _deleted_para_norm(sentence).lower():
            return True
    return False


def _removal_exemption_counters(exempt_removed) -> tuple:
    """(document-keyed Counter, text-only Counter) of pipeline removals.

    The document is part of the key: a removal recorded for `supplement.md`
    may not excuse the same sentence deleted from `main.md` (F004). A bare
    sentence keeps the historical text-only scope for callers that do not
    record a document. Counters make every exemption cover ONE occurrence.
    """
    by_document = Counter()
    by_text = Counter()
    for item in exempt_removed or ():
        if isinstance(item, (tuple, list)) and len(item) >= 2:
            norm = _deleted_para_norm(item[1]).lower()
            if norm:
                by_document[(str(item[0]), norm)] += 1
        else:
            norm = _deleted_para_norm(item).lower()
            if norm:
                by_text[norm] += 1
    return by_document, by_text


def finding_removal_problems(base: Path, package: Path, findings,
                             final_status=None, exempt_removed=(),
                             skipped: list = None,
                             allow_marker_delete: bool = True) -> list:
    """[{id, final, lost}] for findings whose quoted sentence is gone.

    Insertions and deletions are ON by default and are the reviser's call, so
    removing a sentence is a PERMITTED revision choice, not a defect: this
    function never asks for the sentence back and never treats the removal
    itself as a failure. What it makes visible is the ACCOUNTING. A finding
    resolved by removing its sentence is a claim the package no longer carries,
    so its ledger row may not report `fixed` (a repair the package does not
    contain) and the removed claim belongs in the author's manual list. The
    caller decides the severity: `fixed` / `fixed-with-caveat` (or no final
    status at all) over a removed sentence is a misreport; any other disposed
    row is an accepted removal.

    The deletion audit cannot catch this class on its own. Its fact gate
    (`deletion_row_fact_loss_problems`) tracks NUMBERS and IDENTIFIERS that
    survived; a sentence whose "fact" is a wrong word (a premise common
    knowledge rejects) leaves no true value in the base to lose,
    so the removal reads as `OK -- no fact is lost`. This check anchors on the
    FINDING instead: the sentence the reviewer quoted, not the value it
    happened to contain.

    Only sentences the reviewer quoted VERBATIM from the base are judged (a
    summary, a paraphrase or a composite "Results: ... vs 3.1: ..." quote is
    skipped -- a fuzzy base match cannot tell a corrected sentence from a
    deleted one). A removed sentence is excluded for the documented removable
    units (a leaked prompt/instruction, a placeholder, a duplicate whose other
    copy survives -- the matcher credits that copy -- or a sentence the
    orchestrator itself removed). `final_status` maps a finding id to the
    ledger's final status; `skipped` is forwarded to the reader.

    A package with no scannable text units is a coverage GAP (an error the
    caller surfaces) only when a finding's final status claims `fixed` /
    `fixed-with-caveat` over a quoted sentence. With no such claim there is
    nothing the missing text could contradict, so the empty package is not an
    error -- a stub round whose `revised/` holds only raw-data/ must still be
    able to run artifact repair and write its ledger.
    """
    base, package = Path(base), Path(package)
    if not findings or not package.is_dir() or not base.is_dir():
        return []
    findings = list(findings)
    statuses = {str(k).strip(): str(v or "").strip().lower()
                for k, v in (final_status or {}).items()}

    def _claims_fixed_removal() -> bool:
        """A finding whose ledger row says `fixed` over a quoted sentence.

        A package with nothing scannable is a COVERAGE error only when it could
        contradict such a claim. A stub/repair round can leave `revised/` with
        only raw-data/ and an EMPTY ledger: nothing claims the removal, so
        there is nothing to account for, and failing the round here kept the
        artifact repair that writes the ledger unreachable (F68 regression).
        """
        for finding in findings or ():
            if not isinstance(finding, dict):
                continue
            fid = str(finding.get("id") or "").strip()
            if statuses.get(fid) not in ("fixed", "fixed-with-caveat"):
                continue
            if _finding_evidence_units(
                    fid, str(finding.get("evidence") or "").strip()):
                return True
        return False

    rev_units = _content_unit_sentences(package, skipped=skipped)
    if not rev_units:
        if not _claims_fixed_removal():
            return []
        return [{"gap": f"removal accounting could NOT run: {package}/ has no scannable "
                        f"text units, so a finding resolved by removal cannot be checked"}]
    base_units = _content_unit_sentences(base, skipped=skipped)
    if not base_units:
        if not _claims_fixed_removal():
            return []
        return [{"gap": f"removal accounting could NOT run: {base}/ has no scannable "
                        f"text units, so a quoted base sentence cannot be located"}]
    removals = []
    for finding in findings or ():
        if not isinstance(finding, dict):
            continue
        fid = str(finding.get("id") or "").strip()
        evidence = str(finding.get("evidence") or "").strip()
        # A short verbatim quote ("The sky is blue.") is a real unit: the
        # sentence builder already applies the documented 8-character /
        # 2-word floor, so the old extra 20-character gate silently exempted
        # short claims from removal accounting (F049).
        if not fid:
            continue
        units = _finding_evidence_units(fid, evidence)
        if not units:
            continue
        # Judge only sentences the reviewer quoted VERBATIM from the base: a
        # summary, a paraphrase, a composite quote of two locations or a
        # partial quote of a longer sentence is not a locatable unit, and a
        # fuzzy base match cannot tell a corrected sentence from a deleted one.
        # The high floor is what keeps this accounting from flagging a
        # legitimate in-place correction whose new wording shares few tokens
        # with the old (a corrected acronym expansion is the common case).
        quoted = []
        quoted_base = set()
        for b in units:
            for cand in base_units:
                # Every base copy of the quote is judged, not only the first
                # one the matcher happens to pair: with the sentence in both
                # main.md and supplement.md, exempting the supplement copy must
                # not hide the main.md removal (F004/R02).
                if id(cand) in quoted_base:
                    continue
                if _content_unit_similarity(b, cand) < _FINDING_QUOTE_MATCH:
                    continue
                quoted_base.add(id(cand))
                unit = dict(b)
                unit["document"] = cand.get("document")
                unit["line"] = cand.get("line")
                unit["sentence_index"] = cand.get(
                    "sentence_index", b.get("sentence_index"))
                quoted.append(unit)
        if not quoted:
            continue
        gone, _added, _pairs = _match_content_unit_pairs(quoted, rev_units)
        # The matcher consumes a candidate one-to-one, so a merge of two base
        # sentences into one delivered sentence leaves the second quoted unit
        # unmatched even though its content survives. Rescue that case here as
        # the soft-deletion gate does: an accounting error must mean the claim
        # is gone, not that its sentence was merged.
        exempt_document, exempt_text = _removal_exemption_counters(exempt_removed)
        lost = []
        for u in gone:
            if _removal_is_artifact(u["text"],
                                    allow_marker_delete=allow_marker_delete):
                continue
            if _content_unit_contained(u, rev_units):
                continue
            norm = _deleted_para_norm(u["text"]).lower()
            doc_key = (str(u.get("document") or ""), norm)
            if exempt_document.get(doc_key, 0) > 0:
                exempt_document[doc_key] -= 1
                continue
            if exempt_text.get(norm, 0) > 0:
                exempt_text[norm] -= 1
                continue
            # One row per finding: two documents losing the same sentence is
            # one removed claim for the warning, not a duplicated sample.
            if u["text"] not in lost:
                lost.append(u["text"])
        if not lost:
            continue
        removals.append({"id": fid, "final": statuses.get(fid, ""),
                         "lost": lost})
    return removals


def finding_removal_messages(removals, package_rel: str = "revised/") -> tuple:
    """(errors, warnings) from `finding_removal_problems` rows.

    `fixed` (or no final status) over a removed sentence is an ERROR: the ledger
    reports a repair the package does not contain. Any other disposition is an
    accepted removal; the warning carries the removed claim to the author. The
    deletion itself is never the error -- insertions and deletions are on.
    """
    errs, warns = [], []
    for row in removals or ():
        if row.get("gap"):
            # A coverage gap is an ERROR, never a silent pass (F68).
            errs.append(str(row["gap"]))
            continue
        fid = row.get("id")
        final = str(row.get("final") or "")
        lost = list(row.get("lost") or ())
        sample = "; ".join(repr(text[:120]) for text in lost[:2])
        if len(lost) > 2:
            sample += f" and {len(lost) - 2} more"
        detail = (f"finding {fid}: the sentence it quotes is absent from "
                  f"{package_rel} ({sample})")
        if final in ("", "fixed", "fixed-with-caveat"):
            errs.append(
                detail + ". Removing the sentence may be allowed by the content-edit "
                "policy, but the ledger may not record the removal as `fixed`: the package "
                "does not contain the repair. Record the finding `manual-required` with the "
                "removed claim and its location so the author decides; keep `fixed` only for "
                "a sentence that is still present (corrected in place).")
        else:
            warns.append(
                detail + f" and the ledger records it `{final}`; the removed claim is not in "
                "the package, so it must also be in the author's manual list.")
    return errs, warns


def revision_ledger_final_status(package: Path, wanted=()) -> dict:
    """{finding id: final edit status} of a package's revision ledger.

    The final outcome is a SECOND column (`final_status` / `status` /
    `disposition`), distinct from the re-verification `verdict`. The removal
    accounting needs the outcome, not the verdict.
    """
    ledger = read_json(Path(package) / "revision_report.json", revive=False, lenient=True)
    if not isinstance(ledger, (list, dict)):
        return {}
    return ledger_final_status_map(ledger, wanted)


def _reason_denies_movement(reason: str) -> bool:
    """Does a clause of `reason` deny the movement/presence it claims?

    F043: `OK — not moved to Methods` / `failed to merge into Results` must be
    refused because the reason says the content did NOT survive. R03: the
    negation has to belong to the movement predicate's own clause. The old
    24-character window also refused a different negated predicate
    (`was not lost and was moved to Methods`) and the additive
    `not only moved but also merged`, both of which are real reasons.

    The same test covers the retention/presence verbs the deletion audit
    accepts (`retained`, `kept`, `reprints`, `listed`, `reads`, ...): a new
    synonym in `_deletion_disposition_ok` without its negated form here would
    let `no values were listed in Methods` close a row.

    Quoted spans are removed before the scan: a `not` inside the quotation of
    the deleted text is not the disposition's own negation (review R04).
    """
    verbs = (r"(?:moved?|moving|merged?|merging|folded?|folding|relocated?|relocating|"
             r"integrated?|integrating|includ\w*|placed?|placing|put|putting|"
             r"found|finding|surviv\w*|retain\w*|keep(?:s|t|ing)?|preserv\w*|"
             r"remain\w*|reprint\w*|reproduc\w*|carr(?:y|ies|ied)|"
             r"record(?:s|ed)?|match(?:es|ed)?|name(?:s|d)?|list(?:s|ed)?|"
             r"suppl(?:y|ies|ied)|repeat(?:s|ed)?|sets?\s+out|reads?|stays?|"
             r"restat\w*|report\w*|unchanged|intact|verbatim|"
             # The presence/preservation synonyms F33 accepts in the OK
             # vocabulary; without their negated form `does not appear` closes
             # a deleted row (review R02).
             r"appear\w*|show(?:s|n|ed)?|cover(?:s|ed)?|replac\w*|present)")
    negations = (r"(?:not|never|no|none|nothing|nowhere|failed|unable|didn['\u2019]t|did\s+not|"
                 r"doesn['\u2019]t|does\s+not|wasn['\u2019]t|isn['\u2019]t|"
                 r"aren['\u2019]t|weren['\u2019]t|hasn['\u2019]t|haven['\u2019]t|"
                 r"couldn['\u2019]t|wouldn['\u2019]t|shouldn['\u2019]t|won['\u2019]t|"
                 r"could\s+not|would\s+not|should\s+not|will\s+not|"
                 r"cannot|can['\u2019]t|without)")
    # A denial can be POST-POSED after the movement word: "moving to Methods
    # was not possible" / "merging into Results could not be done". The old
    # clause test required the negation to precede the verb, so these fell
    # through to the 4-word floor and closed a deleted paragraph as OK (F016).
    postposed = re.compile(
        r"(?i)\b(?:was|were|is|are|could|can|would|will|has|have|had)\s+"
        r"(?:not|never|cannot)\b[^.;\n]{0,30}\b"
        r"(?:possible|done|performed|carried\s+out|made|allowed|feasible|successful)\b")
    # A QUOTATION is not an assertion: `the removed “not one of the six plotted
    # panels” gloss` quotes the deleted text, it does not deny the movement.
    # The 2026-12-09 operator run's D24 row was rejected because the quoted
    # `not` was read as a negation of the later `same` (review R04). Scan the
    # unquoted prose only; double quotes are the manuscript's quotation form
    # (single quotes and apostrophes stay, so `wasn’t` still reads as a denial).
    scan = re.sub(r"\"[^\"]*\"|\u201c[^\u201d]*\u201d", " ", reason)
    clauses = re.split(
        r"(?i)\b(?:and|but|because|while|although|whereas)\b|[.;,]", scan)
    # An explicit positive survival clause elsewhere in the reason overrides a
    # negated movement clause: `not moved to Methods, but merged into Results`
    # states the content survived (F33).
    _survival = re.compile(
        r"(?i)\b(?:moved|merged|relocated|incorporated|transferred|folded|"
        r"integrated|included|absorbed|retained|kept|surviv\w*|"
        r"preserv\w*|reprint\w*|reproduc\w*|carr(?:y|ies|ied)|"
        r"record(?:s|ed)?|match(?:es|ed)?|name(?:s|d)?|list(?:s|ed)?|"
        r"suppl(?:y|ies|ied)|repeat(?:s|ed)?|remains?|reads?|stays?|"
        r"restat\w*|report\w*|unchanged|intact|verbatim|"
        r"appear\w*|show(?:s|n|ed)?|cover(?:s|ed)?|includ\w*|replac\w*|present|"
        r"(?:is|are|was|were)\s+(?:still\s+|also\s+|now\s+)?in|"
        r"(?:now|still|also)\s+in)\b")
    _negation = re.compile(
        r"(?i)(?<![\w-])" + negations + r"(?![\w-])|\bnot\s+(?:only|just)\b")
    # The negated form of every presence/preservation synonym F33 accepts:
    # `does not appear`, `were not shown`, `not covered`, `not replaced`,
    # `appears in no table`. A negation may precede the verb or be post-posed
    # as `in no <location>`/`nowhere`; without this test the claim vocabulary
    # accepted the opposite of the required reason (review R02).
    _presence = (r"(?:appear\w*|show(?:s|n|ed)?|cover(?:s|ed)?|includ\w*|"
                 r"replac\w*|present)")
    _negated_presence = re.compile(
        r"(?i)(?<![\w-])(?:" + negations + r")(?![\w-])\s+"
        r"(?:\w+\s+){0,4}?" + _presence + r"\b"
        r"|\b(?:in|on|at)\s+no\s+(?:tables?|figures?|sections?|paragraphs?|"
        r"lines?|rows?|pages?|lists?|results?|discussions?|methods?|"
        r"appendi(?:x|ces)|supplementary)\b"
        r"|\b" + _presence + r"\b[^.;\n]{0,30}?\bnowhere\b")
    if any(_survival.search(c) and not _negation.search(c) for c in clauses):
        return False
    # The identity bases are reasons too, but they are NOUNS: treating them as
    # movement predicates made a valid "no values were removed from the
    # duplicate" read as a negated movement towards "duplicate". Only a
    # negation attached to the identity basis denies it (`not a duplicate`,
    # `not the same value`); a separated failure (`failed to duplicate`,
    # `unable to be identical`) still denies it (review R03).
    _identity_denial = re.compile(
        r"(?i)(?<![\w-])(?:" + negations + r")(?![\w-])\s+"
        r"(?:to\s+(?:be\s+)?)?"
        r"(?:(?:a|an|the|this|that|these|those)\s+)?"
        r"(?:duplicat\w*|identic\w*|same)\b")
    if any(_identity_denial.search(c) for c in clauses):
        return True
    for clause in clauses:
        # "not only moved but also merged" is additive, not a denial.
        if re.search(r"(?i)\bnot\s+(?:only|just)\b", clause):
            continue
        if postposed.search(clause):
            return True
        if _negated_presence.search(clause):
            return True
        neg = re.search(r"(?i)(?<![\w-])" + negations + r"(?![\w-])", clause)
        verb = re.search(r"(?i)\b" + verbs + r"\b", clause)
        if neg and verb and neg.start() < verb.start():
            return True
    return False


def _reason_denies_survival(reason: str) -> bool:
    """Does a clause of `reason` say a fact-bearing value did NOT survive?

    The `OK` shape is `OK — <why no fact is lost>`. `_reason_denies_movement`
    sees a negated movement/retention verb, but not an explicit loss: `OK —
    duplicate sentence; every fact was lost` names a real identity basis and
    then asserts the opposite of the required claim (2026-12-09 operator run).
    Reject a loss predicate attached to a fact-bearing noun (fact/value/number/
    data/detail/claim/content/information) unless the loss itself is negated
    (`no fact lost`, `values were not lost`).

    A paragraph-level removal is NOT a fact loss: `the duplicate sentence was
    removed` stays a valid reason because it names no fact-bearing object.
    Clauses split on sentence boundaries and contrastive conjunctions, but not
    on a comma, because `same fact, now deleted` states the loss across the
    comma. A clause that also makes a positive survival claim (`facts moved to
    Results`, `removed from Table 1 and now appear in Table 2`) states where
    the facts survived and is not a denial (R01). A positive survival claim in a
    DIFFERENT clause overrides a loss too (F05): `dropped from the 2021 table,
    but the same number survives in Results paragraph 3` says the number
    survived, so the contrastive clause is not discarded. A loss is negated only
    by a negation in its own segment, so `no facts were lost but one value was
    dropped` still denies the later loss (R02).

    The survival claim must be about the LOST fact, not merely about some fact
    noun in the sentence (2026-12-09 review R01): `one value was lost, but the
    data survive in Table 2` says a DIFFERENT fact survived, so it still denies
    the lost value. Across clauses the claim therefore has to bind itself with
    `the same <fact noun>` or a pronoun (`the same number survives in Results`,
    `but it survives`); inside the loss's own clause the survival verb's
    subject has to be the lost noun or its pronoun (`the data were removed ...
    and now appear`, `the fact was removed ... and restated`).

    Reporting verbs (`reported`, `reads`) are NOT survival evidence (F10):
    `one value was lost, as reported in Table 1` reports the loss, it does not
    say the value survived. A stasis claim (`remains`, `stays`) counts only when
    the fact-bearing noun itself is its subject, so `one value was lost and the
    sentence remains in Results paragraph 3` does not hide the lost value.
    """
    fact_nouns = (r"(?:facts?|values?|numbers?|data|details?|claims?|content|"
                  r"information)")
    loss_verbs = (r"(?:lost|losing|loses?|dropped|dropping|drops?|deleted|"
                  r"deleting|deletes?|removed|removing|removes?|discarded|"
                  r"discarding|discards?|erased?|erasing|erases?|omitted?|"
                  r"omitting|omits?|missing|absent|gone)")
    # Carrier/relocation verbs state that the content moved or survives
    # somewhere. `report`/`reads` are deliberately absent: a reporting phrase
    # describes the loss, it does not assert survival (F10).
    relocation = re.compile(
        r"(?i)\b(?:moved?|merged?|relocated?|restat\w*|transferred|folded|"
        r"integrated|included|absorbed|retained|kept|surviv\w*|preserv\w*|"
        r"reprint\w*|reproduc\w*|appear\w*|unchanged|intact|verbatim)\b")
    # A stasis verb is survival evidence only when the fact-bearing noun (or a
    # pronoun standing for it) is its subject: `the values remain in Table 2`
    # survives, `the sentence remains` does not.
    stasis_subject = re.compile(
        r"(?i)(?:\b" + fact_nouns + r"|\b(?:it|they|them))\s+"
        r"(?:(?:still|now|also|all|the|these|those|its|their)\s+){0,3}"
        r"(?:remain\w*|stay\w*)\b")
    neg = (r"(?i)(?<![\w-])(?:not|never|no|none|nothing|without|"
           r"didn['\u2019]t|doesn['\u2019]t|wasn['\u2019]t|isn['\u2019]t|"
           r"aren['\u2019]t|weren['\u2019]t|hasn['\u2019]t|haven['\u2019]t|"
           r"couldn['\u2019]t|wouldn['\u2019]t|shouldn['\u2019]t|won['\u2019]t|"
           # `cannot`/`can't` are negations of the same loss predicate as
           # `couldn't`/`won't`: without them "the value cannot be lost" read
           # as "the value was lost" and refused a valid closure.
           r"cannot|can['\u2019]t|can\s+not)"
           r"(?![\w-])")
    noun_then_verb = re.compile(
        r"(?i)\b" + fact_nouns + r"\b[^.;\n]{0,40}?\b" + loss_verbs + r"\b")
    verb_then_noun = re.compile(
        r"(?i)\b" + loss_verbs + r"\b[^.;\n]{0,40}?\b" + fact_nouns + r"\b")
    _fact_noun = re.compile(r"(?i)\b" + fact_nouns + r"\b")
    _same_fact = re.compile(r"(?i)\b(?:the\s+)?same\s+" + fact_nouns)
    _pronoun = re.compile(r"(?i)\b(?:it|they|them|its|their)\b")

    def _first_fact_noun(text: str) -> str:
        hit = re.search(r"(?i)\b" + fact_nouns + r"\b", text)
        return hit.group(0).lower() if hit else ""

    def _survival_binds(clause: str, position: int, lost_noun: str) -> bool:
        """Does the survival verb at `position` claim the LOST fact?

        A pronoun just before the verb stands for the lost fact; otherwise the
        nearest fact noun before the verb must be the same noun the clause says
        was lost (`the data were removed ... now appear`, `the fact ... was
        removed ... and restated`). A different noun that survives (`one value
        was lost ... the data remain`) does not restore the lost value (R01).
        """
        prefix = clause[:position]
        if re.search(r"(?i)\b(?:it|they|them|its|their)\b[^.;\n]{0,25}$",
                     prefix[-60:]):
            return True
        nouns = list(_fact_noun.finditer(prefix))
        return bool(nouns and nouns[-1].group(0).lower() == lost_noun)

    def _positive_survival(clause: str, cross_clause: bool = False,
                           lost_noun: str = "") -> bool:
        """A clause that claims the content moved/stayed, with no negation."""
        if re.search(neg, clause):
            return False
        if cross_clause:
            # Across clauses the claim must be BOUND to the lost fact: `the
            # same number survives` or a pronoun standing for it. Any other
            # fact noun surviving elsewhere (`one value was lost, but the data
            # survive`) says nothing about the lost value (R01).
            bound = bool(_same_fact.search(clause)
                         or _pronoun.search(clause))
            if not bound:
                return False
            return bool(relocation.search(clause)
                        or stasis_subject.search(clause))
        relocation_hit = relocation.search(clause)
        if relocation_hit:
            if lost_noun:
                return _survival_binds(clause, relocation_hit.start(), lost_noun)
            return True
        stasis_hit = stasis_subject.search(clause)
        if not stasis_hit:
            return False
        if lost_noun:
            claimed = _first_fact_noun(stasis_hit.group(0))
            return claimed == lost_noun or bool(
                re.match(r"(?i)\s*(?:it|they|them)\b", stasis_hit.group(0)))
        return True

    clauses = re.split(
        r"(?i)[.;\n]|\b(?:but|although|while|whereas)\b", reason)
    if any(_positive_survival(c, cross_clause=True) for c in clauses):
        # Another clause states where the facts survived (F05).
        return False
    for clause in clauses:
        losses = (list(noun_then_verb.finditer(clause))
                  + list(verb_then_noun.finditer(clause)))
        for match in losses:
            lost_noun = _first_fact_noun(match.group(0))
            if _positive_survival(clause, lost_noun=lost_noun):
                # The clause says THIS fact moved/remains elsewhere.
                continue
            # `no fact lost` / `values were not lost` negates the loss. The
            # prefix is scoped to this match's own segment so an earlier
            # clause's `no` cannot negate a later, different loss (R02).
            prefix = re.split(
                r"(?i)[,;:]|\b(?:and|but|although|while|whereas)\b",
                clause[:match.start()])[-1]
            if re.search(neg, prefix) or re.search(neg, match.group(0)):
                continue
            return True
    return False


def _deletion_disposition_ok(value, allow_nothing_removed: bool = True) -> bool:
    """Does a DELETED_PARAGRAPHS disposition use the seeded vocabulary?

    The seed's instructions name exactly three shapes: `OK — <why no fact is
    lost>`, `manual-required`, and `fact removed — RP-xxx`. The shared
    `disposition_artifact_problems` only rejects empty/boilerplate cells, so a
    single `x` used to pass the deletion-fact gate without disposing anything.

    The `OK` shape is prose, not a spell: the seed and the audit prompt name
    `duplicate`/`artifact`/`obsolete` as bases and say a paragraph may also
    close when "every fact ... survives at a NAMED location". The accepted
    vocabulary therefore covers the normal retention/presence verbs and the
    location forms actually used in a manuscript package (section and
    back-matter names, `Table 1`/`Figure S3`/`P32`), not only `surviv*` and
    numbered table/figure/paragraph tokens.

    `allow_nothing_removed` is true ONLY for the seed's own empty-table row
    (`expected_rows == 0`, id `-`). On a real deleted row the phrase says the
    opposite of what happened, so it is not a reason and cannot dispose it
    (F191). The same flag scopes the document/count identity (`same document`,
    `same N docx paragraphs`): it is evidence about the whole payload, not a
    fact-survival reason for a real deleted paragraph (F06).
    """
    text = str(value or "").strip()
    if not text:
        return False
    ok = re.match(r"(?i)^OK\s*[\u2014\u2013:-]\s*(.+)$", text)
    if ok:
        # The seeded instruction asks for `OK — <why no fact is lost>`, not
        # merely "some character after the dash": one non-space character
        # (`OK — x`) used to dispose a deleted fact-bearing paragraph. Require
        # an actual reason (>= 4 words), the smallest bar that still admits the
        # documented short closures (`OK — duplicate; no fact lost`).
        reason = ok.group(1).strip()
        # The seed's own empty-table row is `OK — nothing removed`: there is no
        # deleted paragraph to explain, so it is not the one-character closure
        # this check exists to reject -- but only THAT row may use it.
        if reason.lower() in ("nothing removed", "no rows removed"):
            return bool(allow_nothing_removed)
        # A document/count identity (`same 173 docx paragraphs`, `same
        # document`) is evidence about the whole payload, not a fact-survival
        # reason for a real deleted paragraph (F06). It is scoped to the seed's
        # own empty row HERE, before the generic referent/claim branch: that
        # branch used to close `same 173 docx paragraphs survive` on a real
        # deleted row because `same 173 docx paragraphs` is a referent and
        # `survive` is a claim (2026-12-09 review R02).
        document_identity = re.search(
            r"(?i)\bsame\s+(?:(?:\d+\s+)?(?:docx\s+)?(?:paragraphs?|documents?))\b",
            reason)
        if document_identity and not allow_nothing_removed:
            return False
        # A NEGATED movement/merge is not a reason: `OK — not moved to Methods`
        # says the content did NOT survive there, and the old moved-verb branch
        # accepted it as the opposite (F043). Reject it outright instead of
        # letting it fall through to the word-count floor. Only the movement
        # predicate's own clause counts (R03), so a differently negated
        # predicate or an additive "not only moved" stays a real reason.
        if _reason_denies_movement(reason):
            return False
        # The identity/retention vocabulary must not close a row whose own
        # words say the fact/value/number was lost (2026-12-09 operator run).
        if _reason_denies_survival(reason):
            return False
        # Restating the template is not a reason either (F043): it says no fact
        # is lost without naming where anything went. The same holds for
        # "nothing was checked here".
        if re.fullmatch(
                r"(?i)(?:no\s+facts?\s+(?:is|are|was|were)\s+lost|"
                r"nothing\s+(?:was\s+)?(?:lost|removed|checked)(?:\s+here)?)",
                reason):
            return False
        words = re.findall(r"[^\s]+", reason)
        # A short closure that says where the content went ("OK - moved to
        # Methods", "OK - merged into Results", "OK - now in Table 2") is a real
        # reason too. A section WORD alone is not: the old regex accepted
        # "OK - x methods" and even the negation "OK - no results" while
        # rejecting "OK - x", so two-word filler could close a deleted fact
        # (F091). The words must therefore name a section AND say the content
        # moved there.
        if len(words) >= 3 and re.search(
                r"(?i)\b(?:moved|merged|folded|relocated|integrated|reported|restated|"
                r"included|placed|put|now)\b[^.;\n]{0,30}"
                r"\b(?:methods?|results?|discussion|introduction|abstract|"
                r"table\s*\d+|figure\s*\d+|paragraph\s*\d+|supplementary)\b",
                reason):
            return True
        # Four arbitrary words are not a reason. The closure must name a
        # checkable basis: a location/artifact (section, table, figure, line,
        # paragraph, a named document) with a retention claim, or an
        # identity/duplication/obsolescence claim ("duplicate", "identical",
        # "the same fact", "artifact", "obsolete", "no fact", "already stated").
        #
        # The seed and the audit prompt describe these shapes in PROSE, not as
        # a fixed three-word spell: "a duplicate, artifact or obsolete paragraph,
        # or ... every fact ... survives at a NAMED location". An auditor that
        # followed that instruction verbatim ("revised Methods P32 reprints ...",
        # "cover letter paragraph 10 retains ...", "obsolete venue line ... (P5)")
        # was rejected because only `surviv*`/`duplicate` and numbered
        # `Table`/`Figure`/`paragraph` were recognised. That made a correct
        # audit fail every attempt on a different first row (2026-11-29 run).
        # Accept the documented synonyms and the location forms the prompt names.
        named = re.search(
            r"(?i)(?:\b(?:sec(?:tion)?|table|figure|paragraph|line|row|appendix|"
            r"supplement|page|panel)\b\.?\s*[A-Za-z]?\d+|\u00a7\s*\d+|"
            # `P5`/`P32`/`P171` is how the audit prompt's own example and the
            # sessions refer to a numbered paragraph of a named document. The
            # pointer is UPPERCASE: a case-insensitive `p` also matches the
            # start of a statistical `p 0.05`, which is not a location.
            r"\b(?-i:P)\.?\s*\d{1,4}\b|"
            # `L3` is an equally explicit line/paragraph locator ("survives at
            # revised L3"); only the uppercase form is accepted (a lowercase
            # `l` is not a location marker).
            r"\b(?-i:L)\.?\s*\d{1,4}\b|"
            # A ROW-RELATIVE location is checkable too: the seeded row already
            # names the document and line, so "in the same revised paragraph"
            # identifies the one paragraph the disposition is about (F04).
            r"\b(?:same|this|the\s+same)\s+(?:revised\s+)?paragraph\b|"
            # The other locator forms the audit prompt and real sessions use:
            # figure/panel numbers (`Fig. 1`, `Figs. S23-S30`), back-matter
            # entries (`reference 10`), procedure steps (`Step 3`), an uppercase
            # `S1` locator, or a verbatim quoted referent. Each is checkable
            # against the row the seed names.
            r"\bfig(?:ure)?s?\.?\s*[A-Za-z]?\d+|\brefs?\.?\s*\d+|"
            r"\breferences?\s*\d+|\bstep\s*\d+|\b(?-i:S)\d{1,3}\b|"
            r"[\u201c\"][^\u201d\"]{1,80}[\u201d\"]|"
            r"\b[\w./-]+\.(?:md|txt|tex|docx|doc|rtf|pdf|csv)\b)", reason)
        # A no-number location is still checkable when it names the ROW's own
        # unit with a determiner: "the five-reviewer sentence survives", "the
        # biblatex preamble block survives", "the method paragraph survives".
        # The seed row is the paragraph, so such a referent is a location, not
        # filler (F04). A bare "with reference to the revision" is not.
        referent = re.search(
            r"(?i)\b(?:the|this|that|same|revised|its|their|these|those)\b"
            r"[^.;\n]{0,40}?\b(?:sentences?|paragraphs?|legends?|blocks?|tables?|"
            r"figures?|captions?|entries|entry|rows?|references?|lists?|"
            r"statements?|claims?|names?)\b", reason)
        # A section NAME with no number is a checkable location too: the seeded
        # instruction asks for `OK — <why no fact is lost>`, and the documented
        # closure of that shape names where the content went ("OK — content
        # survives in Results"). Requiring a NUMBER after the word rejected
        # that shape while accepting `OK — survives, line 3`, so the shipped
        # e2e seeds failed the audit. The back-matter/document names below are
        # the same kind of location in a manuscript package (the 2026-11-29
        # audit disposed a cover-letter row as "revised cover P9").
        section = re.search(
            r"(?i)\b(?:abstract|introduction|background|related\s+work|"
            r"materials?\s+and\s+methods|methods?|results?|discussion|"
            r"conclusions?|limitations|acknowledg(?:e)?ments?|"
            r"supplementary(?:\s+(?:information|material|text|table|figure))?|"
            r"appendix|main\s+text|front\s+matter|back\s+matter|cover\s+letter|"
            r"response\s+(?:to\s+)?(?:the\s+)?reviewers?|rebuttal|title\s+page|"
            r"author\s+contributions?|funding(?:\s+statement)?|"
            r"ethics\s+statement|data\s+availability|"
            r"competing\s+interests?|conflict\s+of\s+interest|"
            r"references|reference\s+list|bibliography)\b", reason)
        # Retention/presence claims are the same statement in different words:
        # a fact "survives" at a location iff the revision "keeps", "retains",
        # "preserves", "reprints", "reproduces", "carries", "records",
        # "reports", "lists", "names", "matches" or "supplies" it there. The
        # seed's `artifact`/`obsolete` bases are claims too. The narrow old list
        # rejected the first three synonym families outright.
        claim = re.search(
            r"(?i)\b(?:duplicate|redundant|identical|surviv\w*|retain\w*|preserv\w*|"
            r"keep(?:s|t|ing)?|remain\w*|unchanged|intact|verbatim|"
            r"reprint\w*|reproduc\w*|carr(?:y|ies|ied)|record(?:s|ed)?|"
            r"match(?:es|ed)?|name(?:s|d)?|list(?:s|ed)?|"
            r"suppl(?:y|ies|ied)|repeat(?:s|ed)?|restat\w*|report(?:s|ed)?|"
            r"reads?|sets?\s+out|stays?|"
            # Ordinary presence/preservation verbs the audit prompt's
            # `OK — <why no fact is lost>` shape accepts (F33).
            r"appear\w*|show(?:s|n|ed)?|cover(?:s|ed)?|includ\w*|replac\w*|"
            # The movement guard above already reads "is still/also/now in"
            # as a survival claim; the retention vocabulary must accept the
            # same phrase instead of refusing the valid disposition.
            r"(?:is|are|was|were)\s+(?:still\s+|also\s+|now\s+)?in\b|"
            r"(?:is|are|was|were|remains?|still|also|now)\s+"
            r"(?:still\s+|also\s+|now\s+)?present\b|"
            r"same\s+(?:fact|statement|sentence|value|content|definition|"
            r"meaning|term|symbol|wording)|"
            r"no\s+(?:fact|value|information)|nothing\s+(?:new|additional)|"
            r"already\s+(?:stated|present|reported|covered)|"
            r"not\s+(?:changed|removed|lost|altered|affected))\b", reason)
        # An identity/duplication claim is self-sufficient (the original is
        # the surviving copy even when the row does not name it); every other
        # claim must name a checkable location (a numbered one or a section
        # name). `OK — survives` and `OK — line 3` each carry only one half and
        # close nothing (F041).
        identity = re.search(
            r"(?i)\b(?:duplicate|redundant|identical|"
            r"same\s+(?:fact|statement|sentence|value|content))\b", reason)
        # The seed names `artifact`/`obsolete` as a basis in their own right,
        # so no location is required -- but a bare adjective is the same
        # non-reason as `OK — survives`: require it to say WHAT is obsolete or
        # an artifact (>= 2 tokens). A NEGATED occurrence is not the basis
        # (`OK — not obsolete`), but another, un-negated basis in the same
        # reason still is (`OK — not obsolete, but an artifact`), so test each
        # occurrence instead of nullifying the whole branch.
        _intrinsic_re = re.compile(
            r"(?i)\b(?:artifact|obsolete|superseded|outdated|out\s+of\s+date|"
            r"no\s+longer\s+(?:applies|relevant|accurate|current|valid|used))\b")
        _negated_basis = re.compile(
            r"(?i)\b(?:not|never|no|none|nothing|isn['\u2019]t|aren['\u2019]t|"
            r"wasn['\u2019]t|weren['\u2019]t|no\s+longer)\b"
            r"(?:\s+\w+){0,3}\s+(?:an?\s+)?$")
        intrinsic = next(
            (m for m in _intrinsic_re.finditer(reason)
             if not _negated_basis.search(reason[:m.start()])), None)
        # "OK — an artifact" / "OK — it is obsolete" names no WHAT: the code
        # comment requires the reason to say what is obsolete or an artifact,
        # and the old two-token floor accepted article/pronoun + adjective.
        _basis_words = {"a", "an", "the", "it", "this", "that", "these", "those",
                        "is", "are", "was", "were", "be", "being", "been", "as",
                        "of", "for", "and", "or", "to", "in", "on", "by", "with"}
        _intrinsic_words = {"artifact", "obsolete", "superseded", "outdated",
                            "out", "dated", "no", "longer", "applies", "relevant",
                            "accurate", "current", "valid", "used", "date"}
        _content_words = [w for w in re.findall(r"[A-Za-z][A-Za-z'-]*", reason.lower())
                          if w not in _basis_words and w not in _intrinsic_words]
        return (bool(identity)
                or (bool(allow_nothing_removed) and bool(document_identity))
                or (bool(intrinsic) and bool(_content_words))
                or (bool(claim) and (bool(named) or bool(referent) or bool(section))))
    if re.match(r"(?i)^manual-required\b", text):
        return True
    if re.match(r"(?i)^fact\s+removed\s*[\u2014\u2013:-]\s*RP-\d+\b", text):
        return True
    return False


# =====================================================================
# OUTLINE / DISPOSITION-ARTIFACT GATE
#
# Split out of p06_postchecks.py to keep every part under the documented
# 10,000-line limit (the 2026-11-22 fix-bugs wave pushed p06 over). Resolved at
# CALL time from the shared globals.
# =====================================================================

def row_label(row: dict) -> str:
    """A short, human-usable identifier for one artifact-table row."""
    doc = str(row.get("document") or "").strip()
    head = str(row.get("heading") or "").strip()
    para = str(row.get("paragraph") or "").strip()
    if doc or head or para:
        bits = [b for b in (doc, head, (f"para {para}" if para else "")) if b]
        return " / ".join(bits)[:80]
    for k in ("acronym", "term", "figure", "caption", "item", "field", "check", "kind", "id"):
        v = str(row.get(k) or "").strip()
        if v:
            return f"{k}={v}"[:80]
    return ""


def _quote(text: str, limit: int) -> str:
    """`repr()` of a message excerpt, with an explicit marker when it is cut."""
    text = str(text or "")
    return repr(text[:limit]) + (" (truncated)" if len(text) > limit else "")


def outline_artifact_problems(rows: list) -> list:
    """An OUTLINE whose summaries are echoed first sentences / one verdict."""
    problems = []
    rows = [r for r in rows if r]
    if not rows:
        return problems
    summaries = [str(r.get("summary") or "").strip() for r in rows]
    firsts = [str(r.get("first sentence") or "").strip() for r in rows]
    empty = sum(1 for s in summaries if not s)
    echoed = 0
    for s, f in zip(summaries, firsts):
        if s and f and len(s) > 12 and (f.startswith(s) or s.startswith(f[:len(s)])):
            echoed += 1
    if empty > max(2, int(len(rows) * 0.2)):
        where = [l for l in (row_label(r) for r in rows
                             if not str(r.get("summary") or "").strip()) if l][:4]
        problems.append(f"{empty} of {len(rows)} OUTLINE rows carry no summary "
                        f"(the hierarchy pass cannot be audited)"
                        + (f" -- e.g. {', '.join(where)}" if where else ""))
    if echoed > int(len(rows) * 0.5):
        problems.append(f"{echoed} of {len(rows)} summaries are copies of the row's first "
                        f"sentence -- write what the paragraph CLAIMS")
    # The OUTLINE table's disposition column may be spelled `resolution`/`verdict`
    # (DISPOSITION_COLUMNS); reading only `disposition` let a repeated boilerplate
    # verdict hide in the alias column (F159).
    _dkey = next((k for k in DISPOSITION_COLUMNS if k in rows[0]), "disposition")
    verdicts = [str(r.get(_dkey) or "").strip().lower() for r in rows
                if str(r.get(_dkey) or "").strip()]
    if verdicts:
        text, n = Counter(verdicts).most_common(1)[0]
        if n >= 10 and n / len(rows) >= 0.8 and not _names_check_or_finding(text):
            same = [r for r in rows
                    if str(r.get(_dkey) or "").strip().lower() == text]
            where = [l for l in (row_label(r) for r in same) if l][:4]
            problems.append(f"{n} of {len(rows)} OUTLINE rows carry the same verdict "
                            f"({_quote(text, 120)}) -- dispose each row against its own heading"
                            + (f" -- rows: {', '.join(where)}" if where else ""))
    return problems

def declared_removed_files(package: Path) -> set:
    """Package-relative paths the stage recorded as DELIBERATELY removed.

    A revision or integration package may need to delete a base file (for
    example a duplicate-format figure removed under a confirmed finding). The
    recovery layer restores every missing base file, which undid that fix before
    publish (F03). The stage records whole-file removals in the package's
    `revision_report.json` under `removed_files` as objects carrying `file`,
    `finding` (an id or "none") and a non-empty `reason`; only those exact
    package-relative paths are exempt from backfill. A bare string entry, a
    missing/placeholder finding or reason, a read-only evidence file and a
    mandatory submission document are NOT exempt (the prompt forbids removing
    them), so an unvalidated or forbidden drop is restored mechanically.
    """
    package = Path(package)
    doc = read_json(package / "revision_report.json", revive=False, lenient=True)
    if not isinstance(doc, dict):
        return set()
    raw = doc.get("removed_files")
    out = set()
    for item in (raw if isinstance(raw, list) else ()):
        if not isinstance(item, dict):
            continue                      # the prompt requires a documented object
        value = item.get("file")
        rel = strip_leading_dot_slash(str(value or "").replace("\\", "/").strip())
        if not rel or rel.startswith("/") or ".." in Path(rel).parts:
            continue
        finding = str(item.get("finding") or "").strip()
        reason = str(item.get("reason") or "").strip()
        if not reason:
            continue
        if finding.lower() != "none" and not _ANY_FINDING_ID_RE.search(finding):
            continue
        # Read-only evidence is byte-frozen input, never a removable payload.
        if is_evidence_rel(rel):
            continue
        # Mandatory submission documents (manuscript/cover/supplementary
        # document formats, including PDF) may never be deleted by a stage;
        # figures, data, notes and other non-mandatory auxiliary files stay
        # eligible when the finding/reason justify it (F25).
        _p = Path(rel)
        # A document the run declares submission:false is not a mandatory
        # submission document; a justified whole-file removal stays eligible.
        try:
            _decl = declared_document_role(_p.name)
        except NameError:
            _decl = ()
        if _decl and _decl[1] is False:
            out.add(rel)
            continue
        _role = package_document_role(_p.name)
        if _p.suffix.lower() in (".docx", ".doc", ".pdf", ".tex", ".ltx",
                                 ".rtf", ".odt", ".md", ".xlsx") \
                and _role in ("main", "cover", "supp"):
            _tokens = _document_role_tokens(_p.name)
            _aux_re = re.compile(
                r"(?:figure|fig|table|data|dataset|notes?|readme|response|"
                r"review|code)\d*$")
            if _role != "main" or not any(_aux_re.match(t) for t in _tokens):
                continue
        out.add(rel)
    return out
