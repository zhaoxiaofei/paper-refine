# -*- coding: utf-8 -*-
# Part 20/32 of the pipeline -- judge-conflict audit, split from p12 to keep every part under 10,000 lines -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# ======================================================================================
# Cross-judge conflict audit: surface contradictions between independent judges
# ======================================================================================
# The judge panel is deliberately independent: two sessions per version, and the
# same comparison is judged in BOTH directions by different sessions.  That is
# what makes the panel robust, but it also means two sessions can CONTRADICT each
# other about a hard fact: one files a claim as `resolved` while its partner files
# the same claim as `introduced`; one quotes 173-1,307 from a source table while
# the other quotes 508-1,307; or the two directions of one comparison disagree in
# sign.  The aggregation keeps both judgments on purpose (it must not invent an
# adjudication in code), so the disagreement is surfaced as a REQUIRED MANUAL
# CHECK in:
#
#   reports/round<r>_judge_conflicts.json   machine-readable conflicts
#   reports/round<r>_judge_conflicts.md     per-round manual TODO list
#   reports/JUDGE_CONFLICTS_TODO.md         cumulative TODO list over rounds
#
# The mechanical pass below is deterministic and always runs.  When an agent
# backend is available (`--conflict-agent-cmd`, `--agent-cmd`, PAPER_AGENT_CMD,
# or the run/run-decide `--agent`), an optional LLM pass reads the same opinions
# plus the mechanical candidates and can add semantic conflicts the token rules
# miss; its answer is schema-checked and merged, never trusted blindly.  The
# audit never blocks a decision by itself -- it says which items a HUMAN must
# verify before the panel's numbers are cited.
JUDGE_CONFLICT_KINDS = ("score_disagreement", "direction_conflict", "margin_asymmetry",
                        "claim_inversion", "numeric_contradiction", "check_disposition",
                        "other")
JUDGE_CONFLICT_SEVERITIES = ("blocker", "major", "minor")
_JUDGE_CONFLICT_SEV_RANK = {"blocker": 0, "major": 1, "minor": 2}
_JUDGE_CONFLICT_STOPWORDS = {
    "the", "and", "that", "with", "from", "this", "than", "then", "into", "onto",
    "for", "was", "were", "are", "its", "their", "they", "them", "has", "have",
    "had", "not", "but", "one", "two", "both", "same", "also", "only", "more",
    "less", "over", "under", "about", "target", "opponent", "version", "state",
    "states", "stated", "says", "shows", "show", "which", "where", "while",
    "when", "does", "did", "per", "vs", "any", "all",
}
_JUDGE_CONFLICT_TOKEN_RE = re.compile(r"[a-z][a-z0-9_.\-/]{2,}")
# The sign is part of the value: "-12" and "12" are a real contradiction.
# A leading-dot decimal (".05") has no digit before the point; accept it as a
# numeric token too, or `p = .05` vs `p = .50` stays invisible.
# The SIGNED alternative deliberately has no lookbehind: the old single
# alternation tested `(?<![\w.])` BEFORE the optional sign, so a minus glued to
# a word character ("x−12") failed the signed match and restarted at "12",
# losing the sign (F087). The sign is unambiguous when it is present, so the
# token starts at the sign; only an UNSIGNED number is boundary-checked (that
# is what keeps "M4"/"STAR2.7.5c" out). U+2212 (minus) and U+2013 (en dash, as
# manuscripts type a range) are both accepted, then normalized to "-".
_JUDGE_CONFLICT_NUMBER_RE = re.compile(
    # A sign GLUED to a preceding DIGIT is a range dash, not a negative number:
    # `10-12` and `1,307–1,309` must parse as their two positive bounds, or a
    # pure formatting difference manufactured a numeric contradiction (F006).
    # A sign after anything else (`x−12`, `(-12)`) is still a real minus.
    r"(?<!\d)([-\u2212\u2013])(\d[\d,]*(?:\.\d+)?|\.\d+)"
    r"|(?<![\w.])(\d[\d,]*(?:\.\d+)?|\.\d+)")
# A small integer is a COUNT when the text marks it as one: "n = 5", "5
# samples", "12 patients". The magnitude floor below still drops a BARE small
# integer (a figure/check id, a section number, "Table 2"), but no longer every
# small sample size (wave-2 F261): "n = 5 samples" vs "n = 8 samples" is exactly
# the same-claim/different-number contradiction this scanner exists to surface.
_SMALL_COUNT_BEFORE_RE = re.compile(
    r"(?:\b(?:n|N)\s*=\s*|"
    r"\b(?:sample\s+size|count|number)\s*(?:=|is|of|:)?\s*|"
    r"\b(?:n|N)\s*)$")
_SMALL_COUNT_NOUN_RE = re.compile(
    r"\s*(?:samples?|patients?|participants?|subjects?|cells?|mice|rats?|"
    r"animals?|cases?|records?|observations?|sites?|replicates?|items?|units?|"
    r"reads?|specimens?|isolates?|strains?|individuals?|volunteers?|"
    r"respondents?|households?|events?|instances?)\b", re.I)


def _small_integer_is_count(text: str, match) -> bool:
    """True when a below-floor integer is marked as a count in its context."""
    before = text[max(0, match.start() - 24):match.start()]
    after = text[match.end():match.end() + 24]
    return bool(_SMALL_COUNT_BEFORE_RE.search(before)
                or _SMALL_COUNT_NOUN_RE.match(after))


def _conflict_numbers(text, floor: float = 10.0) -> set:
    """Quantitative numbers in a claim/message; ids and panel letters are skipped.

    The floor drops the small INTEGERS that come from check ids and figure
    letters ("M4", "Fig. 3d"), while keeping cell counts, read lengths and
    percentages (36, 50, 152, 170, 508, 1,307, ...). A DECIMAL or a percent
    token is kept at any magnitude: `p = 0.021` vs `p = 0.031` and `5%` vs
    `8%` are exactly the same-claim-different-number contradiction the scanner
    exists to surface, and the magnitude floor used to hide both (they are
    below 10 but are not ids). Figure/panel ids are integers, so the floor's
    false-positive job is unchanged.
    """
    text = str(text or "")
    # Strip finding/check ids BEFORE number extraction: `F-12` and `RP-13` are
    # tokens, not negative numbers, and two reasons citing different ids used to
    # manufacture a numeric contradiction.
    text = re.sub(r"\b[A-Z]{1,4}-\d+\b", " ", text)
    # A labelled display/section reference (`Table 2.1`, `Fig. 3`, `Section
    # 2.1.3`, `Eq. 4`) is an IDENTIFIER, not a measured value: two judges
    # naming different tables are not reporting a numeric contradiction (F14).
    text = re.sub(
        r"(?i)\b(?:tables?|tabs?\.?|figs?\.?|figures?|sections?|sect\.|"
        r"chapters?|ch\.|equations?|eqs?\.|extended\s+data(?:\s+(?:figs?\.?|"
        r"figures?|tables?))?)\s+\d+(?:[.\-\u2013]\d+)*", " ", text)
    # A dotted version/IP-like token (`v2.1.3`, `1.2.3`) is an identifier too.
    text = re.sub(r"\b\d+(?:\.\d+){2,}\b", " ", text)
    out = set()
    for m in _JUDGE_CONFLICT_NUMBER_RE.finditer(text):
        # An ASCII hyphen glued to a word is a hyphenated IDENTIFIER
        # (`miR-21`, `COVID-19`, `IL-6`), not a negative number. U+2212 is a
        # real minus and stays signed (F087); the ASCII hyphen after a letter
        # is the ambiguous spelling this guard resolves (F14).
        if m.group(1) == "-" and m.start() > 0 \
                and (text[m.start() - 1].isalnum() or text[m.start() - 1] == "_"):
            continue
        raw = (m.group(1) + m.group(2)) if m.group(1) else m.group(3)
        tok = raw.replace("\u2212", "-").replace("\u2013", "-").rstrip(",").replace(",", "")
        try:
            v = float(tok)
        except ValueError:
            continue
        # `float('9'*400)` is inf, not an exception; int(v) then raised
        # OverflowError and aborted the mandatory conflict audit on one long
        # numeric token. A non-finite token is not a comparable number.
        if not math.isfinite(v):
            continue
        # The floor is a MAGNITUDE floor: a negative disagreement of the same
        # size is as reportable as its positive twin.
        is_decimal = "." in tok
        # Allow the space some manuscripts put before the sign.
        is_percent = bool(re.match(r"\s*%", text[m.end():]))
        if abs(v) >= float(floor) or is_decimal or is_percent:
            out.add(v if v != int(v) else int(v))
        elif _small_integer_is_count(text, m):
            out.add(v if v != int(v) else int(v))
    return out

def _conflict_tokens(text) -> set:
    toks = {t for t in _JUDGE_CONFLICT_TOKEN_RE.findall(str(text or "").lower())
            if t not in _JUDGE_CONFLICT_STOPWORDS}
    toks |= {F"#{v}" for v in _conflict_numbers(text)}
    return toks


def _conflict_similarity(a, b) -> float:
    ta, tb = _conflict_tokens(a), _conflict_tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def _conflict_item_text(item) -> str:
    if not isinstance(item, dict):
        return ""
    return " ".join(str(item.get("evidence") or "").split())


def _conflict_item_cell(item) -> str:
    if not isinstance(item, dict):
        return "?"
    return (F"{item.get('check') or '?'} "
            F"{item.get('tier') or '?'}/{item.get('severity') or '?'}")


def _conflict_item_severity(item) -> int:
    return {"minor": 1, "major": 2, "critical": 3, "fatal": 4}.get(
        str((item or {}).get("severity") or "").lower(), 0)


def _conflict_items_similar(a, b) -> bool:
    """True when two ledger items are about the same claim (not just same words)."""
    ta, tb = _conflict_tokens(_conflict_item_text(a)), _conflict_tokens(_conflict_item_text(b))
    if not ta or not tb:
        return False
    inter = ta & tb
    sim = len(inter) / float(len(ta | tb))
    shared_numbers = _conflict_numbers(_conflict_item_text(a)) & \
        _conflict_numbers(_conflict_item_text(b))
    if sim >= 0.30:
        return True
    # A claim quoted with the same distinctive numbers and several shared terms
    # is the same claim even when the two judges phrase it differently.
    return len(inter) >= 4 and len(shared_numbers) >= 2


_JUDGE_CONFLICT_MANUAL = {
    "score_disagreement": (
        "Open each cited judge sheet (runs/<id>/scores.json) and the sources its "
        "ledger rows point at; decide which integer the evidence supports. If a "
        "sheet is wrong, fix the underlying text/data and `retry --run <ID>` so the "
        "panel is re-judged; if both readings are defensible, record the resolution "
        "in the round's manual notes before citing the panel's numbers."),
    "direction_conflict": (
        "The two directions of the same comparison disagree after negating one "
        "side. Re-read both sheets' ledgers and the pristine original; verify that "
        "the comparison was scored in the same frame (target vs opponent) and that "
        "no ledger row was filed on the wrong side. Re-judge the sheet whose frame "
        "is wrong (`retry --run <ID>`)."),
    "margin_asymmetry": (
        "The two directions agree on the winner but report different margins. Re-read "
        "both sheets' score bases and the cited evidence; verify that the larger margin "
        "is justified by the sheet's basis rather than a scoring slip. The frame is not "
        "in conflict when both directions have the same sign; record the resolution in "
        "the round's manual notes before citing the panel's numbers."),
    "claim_inversion": (
        "One judge says the target FIXED this claim while another says the target "
        "INTRODUCED it. Open both packages at the cited location and the cited "
        "source artifact, decide which side the text/data support, then re-judge "
        "the losing session after correcting the claim."),
    "numeric_contradiction": (
        "The same claim is quoted with different numbers in two judge sessions. "
        "Recompute the value from the cited producer table/column (file, column, "
        "filter); treat any range that cannot be reproduced as unverified, then "
        "re-judge the sheet that cites it (`retry --run <ID>`)."),
    "check_disposition": (
        "One session marks this check clean while another reports findings (or "
        "could not judge it). Inspect the check's own artifact in both sheets, "
        "decide whether the check was actually run, and re-judge the session whose "
        "disposition is unsupported."),
    "other": ("Two judge sessions disagree; inspect the cited sheets and the source "
              "artifacts, resolve which statement the evidence supports, and re-judge "
              "the unsupported sheet (`retry --run <ID>`)."),
}


def detect_round_judge_conflicts(opinions: list) -> list:
    """Mechanical cross-judge conflicts from one round's opinions (pure).

    `opinions` is the list returned by round_judge_opinions(): one dict per
    resolved directed comparison (judge run, target, opponent, score, ledger
    items, checks).  Returns conflicts in the manual-TODO schema.
    """
    conflicts = []
    by_pair = {}
    for op in opinions or []:
        if not isinstance(op, dict):
            continue
        target, opponent = op.get("target"), op.get("opponent")
        if not target or not opponent:
            continue
        by_pair.setdefault((str(target), str(opponent)), []).append(op)

    def _subject(text) -> str:
        return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()[:80]

    def add(kind, member, opponent, judges, severity, summary, evidence,
            manual=None, subject=""):
        conflicts.append({
            "kind": kind,
            "severity": severity if severity in JUDGE_CONFLICT_SEVERITIES else "major",
            "member": str(member),
            "opponent": str(opponent),
            "judges": sorted({str(j) for j in judges if j}),
            "subject": str(subject or ""),
            "summary": " ".join(str(summary or "").split())[:400],
            "evidence": evidence or [],
            "manual_check": " ".join(
                str(manual or _JUDGE_CONFLICT_MANUAL.get(kind, _JUDGE_CONFLICT_MANUAL["other"]))
                .split())[:800],
            "origin": "mechanical",
        })

    def score_evidence(ops):
        return [{"judge_run": str(o.get("judge_run") or ""), "side": "score",
                 "text": (F"{int(o['score']):+d} (basis {o.get('basis') or '?'}): "
                          F"{' '.join(str(o.get('reason') or '').split())[:180]}")}
                for o in ops if is_int(o.get("score"))]

    # 1. Same directed comparison, different integers from independent sessions.
    for (member, opponent), ops in sorted(by_pair.items()):
        runs = sorted({str(o.get("judge_run")) for o in ops if o.get("judge_run")})
        scores = [int(o["score"]) for o in ops if is_int(o.get("score"))]
        if len(runs) < 2 or len(scores) < 2 or len(set(scores)) < 2:
            continue
        diff = max(scores) - min(scores)
        has_neg, has_pos = any(s < 0 for s in scores), any(s > 0 for s in scores)
        severity = "blocker" if (has_neg and has_pos) else ("major" if diff >= 2 else "minor")
        add("score_disagreement", member, opponent, runs, severity,
            F"independent judges scored {member} vs {opponent} differently: "
            + ", ".join(F"{o.get('judge_run')}={int(o['score']):+d}"
                        for o in ops if is_int(o.get("score"))),
            score_evidence(ops))

    # 2. Same claim treated as resolved by one judge and introduced by another.
    for (member, opponent), ops in sorted(by_pair.items()):
        for i, a in enumerate(ops):
            for b in ops:
                if b is a or a.get("judge_run") == b.get("judge_run"):
                    continue
                for ri in a.get("resolved") or []:
                    for ij in b.get("introduced") or []:
                        if not _conflict_items_similar(ri, ij):
                            continue
                        # EITHER side's tier decides: the mechanical severity
                        # must match the audit prompt, which makes a
                        # correctness- OR preservation-level inversion a
                        # blocker. Reading only the resolved row downgraded a
                        # preservation contradiction (and a mixed pair whose
                        # introduced row was the correctness one) to major.
                        tiers = {str(ri.get("tier") or "").lower(),
                                 str(ij.get("tier") or "").lower()}
                        hi = max(_conflict_item_severity(ri), _conflict_item_severity(ij))
                        severity = ("blocker"
                                    if (tiers & {"correctness", "preservation"}) and hi >= 2
                                    else "major" if hi >= 2 else "minor")
                        add("claim_inversion", member, opponent,
                            [a.get("judge_run"), b.get("judge_run")], severity,
                            (F"{a.get('judge_run')} files the claim as RESOLVED for "
                             F"{member} while {b.get('judge_run')} files it as INTRODUCED: "
                             F"{_conflict_item_text(ri)[:140]}"),
                            [{"judge_run": str(a.get("judge_run") or ""), "side": "resolved",
                              "text": F"{_conflict_item_cell(ri)}: "
                                      F"{_conflict_item_text(ri)[:220]}"},
                             {"judge_run": str(b.get("judge_run") or ""), "side": "introduced",
                              "text": F"{_conflict_item_cell(ij)}: "
                                      F"{_conflict_item_text(ij)[:220]}"}],
                            subject="claim:" + _subject(_conflict_item_text(ri)))

    # 3. Same claim quoted with different numbers (e.g. 173-1,307 vs 508-1,307).
    for (member, opponent), ops in sorted(by_pair.items()):
        for i, a in enumerate(ops):
            for b in ops[i + 1:]:
                if a.get("judge_run") == b.get("judge_run"):
                    continue
                texts_a = [_conflict_item_text(x) for x in
                           (a.get("resolved") or []) + (a.get("introduced") or [])]
                texts_b = [_conflict_item_text(x) for x in
                           (b.get("resolved") or []) + (b.get("introduced") or [])]
                texts_a.append(str(a.get("reason") or ""))
                texts_b.append(str(b.get("reason") or ""))
                candidates = []
                for ta in texts_a:
                    for tb in texts_b:
                        sim = _conflict_similarity(ta, tb)
                        if sim >= 0.25:
                            candidates.append((sim, ta, tb))
                candidates.sort(reverse=True, key=lambda x: x[0])
                chosen = None
                for sim, ta, tb in candidates:
                    nums_a, nums_b = _conflict_numbers(ta), _conflict_numbers(tb)
                    if not (nums_a and nums_b) or nums_a == nums_b:
                        continue
                    # One side citing MORE numbers is detail, not contradiction;
                    # only an exclusive number on BOTH sides is a real conflict.
                    # The old extra guard then dropped the singleton-vs-singleton
                    # case -- the most direct disagreement there is ("n=173
                    # samples" vs "n=508 samples") -- because both sets had one
                    # value (the 2026-10-28 audit's F44).
                    if nums_a <= nums_b or nums_b <= nums_a:
                        continue
                    chosen = (sim, ta, tb, nums_a, nums_b)
                    break
                if chosen is None:
                    continue
                sim, ta, tb, nums_a, nums_b = chosen
                severity = "major" if (len(nums_a) >= 2 and len(nums_b) >= 2) else "minor"
                add("numeric_contradiction", member, opponent,
                    [a.get("judge_run"), b.get("judge_run")], severity,
                    (F"the same claim is quoted with different numbers by "
                     F"{a.get('judge_run')} and {b.get('judge_run')}: "
                     F"{sorted(nums_a)} vs {sorted(nums_b)}"),
                    [{"judge_run": str(a.get("judge_run") or ""), "side": "evidence",
                      "text": ta[:220]},
                     {"judge_run": str(b.get("judge_run") or ""), "side": "evidence",
                      "text": tb[:220]}],
                    subject="numbers:" + "+".join(str(x) for x in sorted(nums_a | nums_b)))

    # 4. The same comparison judged in both directions, with a sign/gap conflict
    #    after negating one side into the other's frame.
    pair_names = sorted({tuple(sorted((m, o))) for (m, o) in by_pair})
    for a, b in pair_names:
        ops_ab, ops_ba = by_pair.get((a, b), []), by_pair.get((b, a), [])
        scores_ab = [int(o["score"]) for o in ops_ab if is_int(o.get("score"))]
        scores_ba = [-int(o["score"]) for o in ops_ba if is_int(o.get("score"))]
        if not scores_ab or not scores_ba:
            continue
        med_ab = float(statistics.median(scores_ab))
        med_ba = float(statistics.median(scores_ba))
        sign_conflict = (med_ab > 0 > med_ba) or (med_ba > 0 > med_ab)
        if not sign_conflict and abs(med_ab - med_ba) < 2:
            continue
        if sign_conflict:
            severity = "major" if min(abs(med_ab), abs(med_ba)) >= 2 else "minor"
            kind = "direction_conflict"
            summary = (F"the two directions of {a} vs {b} disagree: {a}-vs-{b} "
                       F"median {med_ab:+.1f} vs the negated {b}-vs-{a} median "
                       F"{med_ba:+.1f}")
        else:
            # Same winner in both directions: this is a margin asymmetry, not
            # an opposite-frame contradiction. Do not send the operator on a
            # frame re-check for sheets that agree on the sign (F04).
            severity = "minor"
            kind = "margin_asymmetry"
            summary = (F"the two directions of {a} vs {b} agree on the winner but "
                       F"their margins differ: {a}-vs-{b} median {med_ab:+.1f} vs the "
                       F"negated {b}-vs-{a} median {med_ba:+.1f}")
        add(kind, a, b,
            [o.get("judge_run") for o in ops_ab + ops_ba], severity,
            summary, score_evidence(ops_ab + ops_ba))

    # 5. Same comparison, one judge marks a check clean and another files findings
    #    (or could not judge it).
    for (member, opponent), ops in sorted(by_pair.items()):
        runs = sorted({str(o.get("judge_run")) for o in ops if o.get("judge_run")})
        if len(runs) < 2:
            continue
        check_ids = set()
        for o in ops:
            check_ids.update((o.get("checks") or {}).keys())
        conflicting, evidence = [], []
        for cid in sorted(check_ids):
            disp = {}
            for o in ops:
                raw = (o.get("checks") or {}).get(cid)
                if raw is None:
                    continue
                # An agent-authored cell can be empty/whitespace ("" is a legal
                # JSON value in scores.json): splitting it would raise
                # IndexError and the callers' generic handler then skips the
                # WHOLE round's conflicts audit. Degrade per-check, not
                # per-round: the empty disposition simply disagrees with
                # nothing.
                words = str(raw).strip().split()
                disp[str(o.get("judge_run"))] = (words[0] if words else "").lower()
            vals = set(disp.values())
            if "clean" in vals and (vals & {"findings", "unable"}):
                conflicting.append((cid, vals))
                evidence.extend({"judge_run": j, "side": "checks", "text": F"{cid}: {v}"}
                                for j, v in sorted(disp.items()))
        if conflicting:
            add("check_disposition", member, opponent, runs, "minor",
                " / ".join(F"{cid} is clean in one judge's sheet but "
                           + "/".join(sorted(v for v in vals if v != "clean"))
                           + " in another's" for cid, vals in conflicting),
                evidence)
    return conflicts


def _merge_judge_conflicts(mechanical: list, llm: list) -> list:
    """Merge the LLM answer into the mechanical list, one row per real conflict."""
    def base_of(c) -> tuple:
        # The judge set is EVIDENCE for a conflict, not part of its identity:
        # keying on it made the auditor's echo of a mechanical row (same pair,
        # same claim, but only the judges it quoted) a second manual check.
        # The mechanical detector groups UNDIRECTED pairs with sorted(); a
        # swapped LLM echo therefore keyed differently and became a second
        # manual check (F35).
        member, opponent = str(c.get("member")), str(c.get("opponent"))
        return (c.get("kind"), *sorted((member, opponent)))

    def merge_into(old, c):
        if len(str(c.get("summary") or "")) > len(str(old.get("summary") or "")):
            old["summary"] = c["summary"]
        if len(str(c.get("manual_check") or "")) > len(str(old.get("manual_check") or "")):
            old["manual_check"] = c["manual_check"]
        if c.get("subject") and not old.get("subject"):
            old["subject"] = c["subject"]
        judges = sorted({str(j) for j in (old.get("judges") or []) + (c.get("judges") or [])
                         if j})
        if judges:
            old["judges"] = judges
        seen = {(e.get("judge_run"), e.get("side"), e.get("text"))
                for e in old.get("evidence") or []}
        for e in c.get("evidence") or []:
            k = (e.get("judge_run"), e.get("side"), e.get("text"))
            if k not in seen:
                old.setdefault("evidence", []).append(e)
                seen.add(k)
        if _JUDGE_CONFLICT_SEV_RANK.get(c.get("severity"), 9) < \
                _JUDGE_CONFLICT_SEV_RANK.get(old.get("severity"), 9):
            old["severity"] = c["severity"]

    merged, index = [], {}
    for c in list(mechanical or []) + list(llm or []):
        if not isinstance(c, dict):
            continue
        base = base_of(c)
        subject = str(c.get("subject") or "")
        key = base + (subject,)
        if key in index:
            merge_into(merged[index[key]], c)
            continue
        # An LLM row attaches only to the UNIQUE same-base conflict. A
        # subjectless row among two mechanical subjects used to merge into the
        # first one, overwriting its summary/severity and leaving the other
        # untouched; refusing is a visible extra row, merging is silent harm.
        candidates = [i for i, x in enumerate(merged)
                      if base_of(x) == base and (not x.get("subject") or not subject)]
        if len(candidates) == 1:
            merge_into(merged[candidates[0]], c)
            # Register the merged row under the key it now has. Without this a
            # DUPLICATE LLM row (same base+subject) failed the key lookup,
            # failed the unique-candidate test (the row now has that subject)
            # and was appended as a second conflict row (F67).
            index[key] = candidates[0]
            index[base + (str(merged[candidates[0]].get("subject") or ""),)] = candidates[0]
            continue
        index[key] = len(merged)
        merged.append(dict(c))
    merged.sort(key=lambda c: (_JUDGE_CONFLICT_SEV_RANK.get(c.get("severity"), 9),
                               str(c.get("kind")), str(c.get("member")),
                               str(c.get("opponent"))))
    return merged


def _judge_conflict_counts(conflicts: list) -> dict:
    counts = {sev: 0 for sev in JUDGE_CONFLICT_SEVERITIES}
    for c in conflicts or []:
        sev = str(c.get("severity") or "major")
        counts[sev] = counts.get(sev, 0) + 1
    # Count EVERY row: a legacy severity outside the current three was listed
    # but excluded from the total (F089).
    counts["total"] = sum(v for k, v in counts.items() if k != "total")
    return counts


def round_judge_opinions(ctx: Ctx, r: int, field=None, coverage: dict = None) -> list:
    """Every resolved directed comparison of one round's (newest) judge sheets.

    Mirrors aggregate_round's sheet selection: the newest valid sheet per
    (target, judge index), opponents resolved through the run's label_map.  The
    returned dicts carry the raw ledger items and `checks` dispositions, which
    the aggregated score rows drop.

    `field` is the round's field the CALLER aggregated (aggregate_round's list)
    and must be passed whenever the round record may not carry one yet: a
    `run`'s conflict audit executes BEFORE finalize_round() writes `field` into
    the round record, so reading the record alone made the audit treat every
    comparison as out-of-field and certify an empty panel as "0 conflicts"
    (2026-10-06, neohetero-04to05-1006-0354-47c5306 round 1: 16 sheets and 112
    comparisons -> 0 opinions).  `None` falls back to the record's own field.

    When `coverage` is a dict it is filled with the extraction accounting:
    how many listed comparisons were extracted, and why the rest were dropped.
    A caller must not present a PARTIAL extraction as a complete audit (F028).
    """
    r = int(r)
    rrec = ctx.round_rec(r)
    if field is None:
        field = rrec.get("field")
    field_ids = {str(v) for v in (field or [])}
    # Mirror aggregate_round's panel: a round with a judge-session selection
    # (--only r1_judge_w2_j1) judges only those sessions, and a judge index
    # outside the configured 1..judges range is a stale sheet, not a conflict.
    judges = int(round_judges(ctx, r))
    selection = judge_selection(ctx, r)
    sheets = []
    for rec in ctx.runs(kind="judge", round_no=r):
        if rec.get("status") != "done":
            continue
        j = rec.get("judge_index")
        if not is_int(j) or not (1 <= int(j) <= judges):
            continue
        if selection and (str(rec.get("target_id") or ""), int(j)) not in selection:
            continue
        sheets.append(rec)
    newest = {}

    def _usable(rec) -> bool:
        sj = rec.get("scores")
        return isinstance(sj, dict) and bool(sj.get("comparisons"))

    for rec in sorted(sheets, key=lambda x: (str(x.get("finished") or x.get("created") or ""),
                                             str(x.get("id")))):
        key = (rec.get("target_id"), rec.get("judge_index"))
        prev = newest.get(key)
        # A NEWER EMPTY sheet must not supersede a valid older one (F22); it is
        # kept only when there is no usable sheet for the slot, so the coverage
        # count still reports it as unreadable.
        if prev is None or _usable(rec) or not _usable(prev):
            newest[key] = rec
    opinions = []
    listed = 0
    unreadable_sheets = 0
    dropped = {}

    def _drop(reason):
        dropped[reason] = dropped.get(reason, 0) + 1

    _seen_opinions = set()
    for _slot, rec in sorted(newest.items(),
                             key=lambda kv: (str(kv[0][0]), str(kv[0][1]))):
        target = str(rec.get("target_id"))
        if target not in field_ids:
            continue
        sj = rec.get("scores")
        if not isinstance(sj, dict) or not (sj.get("comparisons") or []):
            unreadable_sheets += 1
            continue
        lm = rec.get("label_map") or {}
        if not isinstance(lm, dict):
            lm = {}
        for comp in sj.get("comparisons") or []:
            listed += 1
            if not isinstance(comp, dict):
                _drop("not_a_mapping")
                continue
            label = comp.get("opponent_label")
            score = comp.get("score")
            opp = lm.get(_norm_opponent_label(label))
            if opp is None:
                _drop("unresolved_opponent_label")
                continue
            if str(opp) not in field_ids:
                # An opponent deduplicated out of this round's field: not a
                # coverage gap for THIS field, but counted for transparency.
                _drop("out_of_field")
                continue
            if opp == target:
                _drop("self_comparison")
                continue
            _dup_key = (target, rec.get("judge_index"), str(opp))
            if _dup_key in _seen_opinions:
                # aggregate_round keeps one opinion per
                # (target, judge_index, opponent); a sheet that lists the same
                # opponent twice must not shift the median (F045).
                _drop("duplicate_opponent")
                continue
            if not is_int(score):
                _drop("missing_score")
                continue
            if not (SCORE_MIN <= score <= SCORE_MAX):
                _drop("out_of_range_score")
                continue
            # An abstention (every check `unable`) is NOT a vote: aggregate_round
            # drops it, and copying it here made a phantom direction_conflict
            # against a real score and a false "complete" coverage claim (F002).
            if judge_comparison_abstained(comp):
                _drop("abstained")
                continue
            # Reserve the (target, judge_index, opponent) slot only for an
            # opinion that actually counts: a rejected first occurrence
            # (missing/out-of-range score, abstention) must not mask a valid
            # later row for the same opponent (F67).
            _seen_opinions.add(_dup_key)
            opinions.append({
                "judge_run": str(rec.get("id") or ""),
                "judge_index": int(rec.get("judge_index")),
                "target": target,
                "opponent": str(opp),
                "opponent_label": label,
                "score": int(score),
                "basis": comp.get("basis"),
                "reason": str(comp.get("reason") or ""),
                "resolved": [it for it in (comp.get("resolved") or [])
                             if isinstance(it, dict)],
                "introduced": [it for it in (comp.get("introduced") or [])
                               if isinstance(it, dict)],
                "checks": comp.get("checks") if isinstance(comp.get("checks"), dict) else {},
            })
    if isinstance(coverage, dict):
        inapplicable = int(dropped.get("out_of_field") or 0)
        # A DUPLICATE opponent row and a SELF-comparison row are structural
        # no-ops: aggregate_round keeps exactly one opinion per
        # (target, judge_index, opponent) and a version is never compared with
        # itself, so neither is a comparison the audit failed to perform.
        # Counting them as "could not be audited" made coverage["complete"]
        # false and `write_round_judge_conflicts` refuse a report for a panel
        # that WAS fully audited -- one repeated label then blocked
        # certification of a complete round (F110).
        #
        # An ABSTENTION deliberately stays in `unusable` (F002): a comparison
        # whose every check is `unable` is a directed judgment the panel did not
        # make, so the audit may not claim complete coverage of it. That is the
        # opposite of a benign sheet artifact and must keep refusing a
        # "fully audited" report. A genuine extraction failure (unresolved
        # label, missing/out-of-range score, non-mapping row) counts too.
        structural = sum(int(dropped.get(k) or 0)
                         for k in ("duplicate_opponent", "self_comparison"))
        unusable = max(0, (listed - len(opinions)) - inapplicable - structural)
        coverage.update({
            "sheets_selected": len(newest),
            "sheets_unreadable": unreadable_sheets,
            "comparisons_listed": listed,
            "comparisons_extracted": len(opinions),
            "comparisons_dropped": listed - len(opinions),
            "abstained": int(dropped.get("abstained") or 0),
            "structural_drops": structural,
            "dropped": dict(sorted(dropped.items())),
            "complete": bool(unusable == 0 and unreadable_sheets == 0),
        })
    return opinions


def _normalize_llm_conflicts(data) -> list:
    """Schema-check the LLM's conflicts.json (bad rows are dropped, never trusted)."""
    out = []
    if not isinstance(data, dict):
        return out
    for c in data.get("conflicts") or []:
        if not isinstance(c, dict):
            continue
        kind = str(c.get("kind") or "other").strip().lower()
        if kind not in JUDGE_CONFLICT_KINDS:
            kind = "other"
        severity = str(c.get("severity") or "major").strip().lower()
        if severity not in JUDGE_CONFLICT_SEVERITIES:
            severity = "major"
        member = str(c.get("member") or c.get("target") or "").strip()
        opponent = str(c.get("opponent") or "").strip()
        summary = " ".join(str(c.get("summary") or "").split())[:400]
        manual = " ".join(str(c.get("manual_check") or "").split())[:800]
        evidence = []
        _quotes = c.get("quotes")
        if _quotes is not None and not isinstance(_quotes, list):
            # The schema requires a list of quote objects; a scalar/dict/string
            # used to raise TypeError or iterate keys/characters as bogus
            # evidence. Treat the row as malformed (skipped like a quote-less
            # row) instead of aborting the whole LLM conflict audit.
            continue
        for q in _quotes or []:
            if isinstance(q, dict):
                evidence.append({
                    "judge_run": str(q.get("judge_run") or q.get("judge") or ""),
                    "side": str(q.get("side") or "evidence"),
                    "text": " ".join(str(q.get("text") or q.get("evidence") or "").split())[:300]})
            elif isinstance(q, str):
                evidence.append({"judge_run": "", "side": "evidence",
                                 "text": " ".join(q.split())[:300]})
        # A conflict with no judge words is a fabricated blocker: the manual
        # TODO must require at least one quote that the validator can bind to
        # the cited opinions.
        if not evidence:
            continue
        if not manual:
            manual = _JUDGE_CONFLICT_MANUAL.get(kind, _JUDGE_CONFLICT_MANUAL["other"])
        out.append({
            "kind": kind, "severity": severity, "member": member, "opponent": opponent,
            "judges": [str(j) for j in (c.get("judge_runs") or c.get("judges") or []) if j],
            "subject": str(c.get("subject") or ""),
            "summary": summary, "evidence": evidence, "manual_check": manual,
            "origin": "llm",
        })
    return out


def _judge_conflict_agent_prompt(r: int) -> str:
    return with_context_budget(CONTRADICTION_RULE + F"""You are the pipeline's cross-judge CONFLICT AUDITOR for round {int(r)}.

The pipeline has just collected the round's independent judge sessions. Two judges
can legitimately differ by a point, but they can also CONTRADICT each other about a
hard fact: the same comparison scored with opposite signs; the same claim filed as
`resolved` by one session and `introduced` by another; different numbers quoted for
the same source table/sentence; or one session marking a check `clean` while another
files findings for it.

Inputs in this directory:
  * judge_opinions.json       every resolved directed comparison of the round:
                              judge_run, judge_index, target, opponent, score, basis,
                              reason, resolved[]/introduced[] ledger items and checks{{}}.
                              Ledger items carry {{check, tier, severity, evidence}}.
  * candidate_conflicts.json  the mechanical pass's candidate conflicts (same schema
                              as the output). Treat them as candidates, not truth.

TASK
1. Verify each candidate against judge_opinions.json.
2. Find any ADDITIONAL genuine conflict the mechanical rules miss (e.g. two judges
   citing different producer files for the same claim, one treating a change as an
   improvement and the other as a regression, or evidence that cannot both be true).
3. Do NOT report benign wording differences, a one-point difference with the same
   sign, or a difference that the two ledgers themselves explain. If there is no
   genuine conflict, return an empty list.
4. Never invent evidence: quote only the judge sheets' own text and name the judge
   run ids exactly as they appear in judge_opinions.json.

Write `conflicts.json` in this directory with EXACTLY this schema (no extra text):
{{
  "conflicts": [
    {{
      "kind": "score_disagreement|direction_conflict|margin_asymmetry|claim_inversion|numeric_contradiction|check_disposition|other",
      "severity": "blocker|major|minor",
      "member": "<version id the conflict is about>",
      "opponent": "<other version id>",
      "judge_runs": ["<run id>", "..."],
      "summary": "<<= 40 words: what the two judges say that cannot both be true>",
      "quotes": [
        {{"judge_run": "<run id>", "side": "score|resolved|introduced|checks|evidence",
          "text": "<<= 40 words of the sheet's own text>"}}
      ],
      "manual_check": "<<= 50 words: exactly what a human must verify, and where>"
    }}
  ]
}}

`severity` is `blocker` when a correctness- or preservation-level disagreement
flips a comparison, `major` for a factual conflict that changes a reported value,
and `minor` for a same-sign or bookkeeping conflict. Write only `conflicts.json`;
do not modify any other file.
""")


def run_judge_conflict_agent(ctx: Ctx, r: int, payload: dict, cmd: list,
                             timeout: int = None) -> tuple:
    """Run the optional LLM conflict audit; returns (conflicts, info).

    The session is a small, self-contained sandbox next to the round's reports.
    Its answer is only accepted when it parses and follows the schema; any other
    outcome is recorded in `info` and the mechanical conflicts remain the answer.
    """
    # NB: NOT "judge_conflict_*" -- instrumentation/tests classify sandboxes by
    # name and a "judge_" prefix would read as a judge session.  The audit is a
    # separate, lightweight session.
    sb = safe_mkdir(ctx.reports_dir / F"conflict_check_round{int(r)}")
    write_json_atomic(sb / "judge_opinions.json", payload)
    write_json_atomic(sb / "candidate_conflicts.json",
                      {"conflicts": payload.get("candidate_conflicts") or []})
    write_text_atomic(sb / "PROMPT.md", _judge_conflict_agent_prompt(r))
    answer = sb / "conflicts.json"
    try:
        if answer.exists():
            answer.unlink()
    except OSError:
        pass
    rec = {"id": F"conflict_round{int(r)}", "kind": "conflicts", "attempts_done": 0}
    # The CLI documents "default: 900, capped at 1800"; the old `max(60, ...)`
    # also raised every smaller caller timeout to 60 s, so a smoke probe could
    # not bound the session it asked for. Honour the request, keep only the
    # documented upper cap, and record both values on the run.
    seconds = min(int(timeout), 1800) if timeout is not None else 900
    res = _execute_attempt_in(sb, rec, [str(x) for x in cmd], seconds,
                              prompt_name="PROMPT.md", log_name="_agent.log",
                              archive_marker=False)
    info = {"used": True, "command": [str(x) for x in cmd], "rc": res.get("rc"),
            "error": res.get("error"), "duration": round(float(res.get("dur") or 0.0), 1),
            "timeout_requested": timeout, "timeout": seconds,
            "sandbox": str(sb)}
    data = read_json(answer, revive=False, lenient=True)
    if not isinstance(data, dict):
        info["error"] = info.get("error") or "the agent wrote no parseable conflicts.json"
        info["ok"] = False
        return [], info
    raw_conflicts = data.get("conflicts")
    if not isinstance(raw_conflicts, list):
        # An object/string here used to be iterated as its keys/characters and
        # every entry dropped, so a schema-violating answer was cached as a
        # SUCCESSFUL zero-conflict audit (and never retried). Refuse it.
        got = "missing" if raw_conflicts is None else type(raw_conflicts).__name__
        info["error"] = F"conflicts.json's 'conflicts' must be an array, got {got}"
        info["ok"] = False
        return [], info
    malformed = sum(1 for c in raw_conflicts if not isinstance(c, dict))
    if malformed:
        info["rejected_malformed"] = malformed
    conflicts = _normalize_llm_conflicts(data)
    kept, rejected = _validate_llm_conflicts(conflicts, payload.get("opinions") or [])
    info["conflicts"] = len(kept)
    info["rejected_conflicts"] = len(rejected)
    if rejected:
        info["rejected"] = rejected[:10]
    info["ok"] = True
    return kept, info


def _conflict_dict_rows(value) -> tuple:
    """(dict rows, dropped count) of a stored `conflicts` value.

    The normalizer refuses a non-dict row when it WRITES a report, but these
    readers also open hand-edited/partially-written reports; calling ``.get()``
    on every entry crashed the command. Skip junk, and count it so the report
    says the row was ignored instead of presenting a shorter clean list.
    """
    if isinstance(value, list):
        rows = [c for c in value if isinstance(c, dict)]
        return rows, len(value) - len(rows)
    if value in (None, ""):
        return [], 0
    return [], 1


def _judges_per_version_of(ctx, r) -> "int | None":
    """`ctx.judges_count(r)` when the context offers it, else None.

    A duck-typed/pre-flight context (the stub callers in the suites) has no
    state registry; the report then omits the single-judge note instead of
    raising.
    """
    try:
        return int(ctx.judges_count(r))
    except (AttributeError, TypeError, ValueError):
        return None


def judge_conflicts_markdown(data: dict) -> str:
    """The per-round MANUAL TODO list (checkbox items) for the report files."""
    # `round` is schema-accepted as any JSON value; int() on a non-numeric
    # string/list aborted the manual-check renderer. Numeric strings stay
    # accepted (the legacy spelling), everything else renders as round 0.
    try:
        r = int(data.get("round") or 0)
    except (TypeError, ValueError):
        r = 0
    conflicts, dropped = _conflict_dict_rows(data.get("conflicts"))
    counts = data.get("counts")
    if not isinstance(counts, dict) or dropped:
        # A partially written report can carry a list/string here; rendering
        # must recompute from the rows it did parse instead of crashing.
        counts = _judge_conflict_counts(conflicts)
    _jpv = data.get("judges_per_version")
    _total = counts.get("total", len(conflicts))
    lines = [
        F"# Judge-conflict manual checks — round {r}",
        "",
        (F"Generated {data.get('generated')}; zero conflicts detected — the directed "
         F"comparison pairs across versions were still checked; independence is across "
         F"directed judge sessions, not a second judge on the same target."
         if _jpv == 1 and not _total else
         F"Generated {data.get('generated')}; {_total} conflict(s) flagged: "
         F"{counts.get('blocker', 0)} blocker, {counts.get('major', 0)} major, "
         F"{counts.get('minor', 0)} minor."),
        "",
        "The judge panel is independent on purpose: its sessions are allowed to disagree, "
        "and the aggregation keeps both judgments. These items are therefore REQUIRED "
        "MANUAL CHECKS — the panel's numbers for the affected comparisons must not be "
        "cited until a human has resolved them. Each item names the judge runs, the "
        "conflicting statements, and what to verify.",
        "",
        F"Machine-readable form: `reports/round{r}_judge_conflicts.json`. "
        "After fixing a sheet's input, re-judge it with `retry --run <ID>` and re-decide.",
        "",
    ]
    _cov = data.get("coverage")
    # A hand-edited/partial report may carry a scalar here; the sibling `counts`
    # member is shape-checked, and rendering must not abort (F30).
    cov = _cov if isinstance(_cov, dict) else {}
    if cov:
        lines.append(
            F"Coverage: {cov.get('comparisons_extracted', 0)} of "
            F"{cov.get('comparisons_listed', 0)} listed directed comparison(s) were auditable"
            + ("" if cov.get("complete", True)
               else F" -- dropped: {cov.get('dropped')}"))
        lines.append("")
    if dropped:
        lines.append(F"Warning: {dropped} malformed conflict row(s) were ignored; "
                     "the machine-readable report is the source of truth.")
        lines.append("")
    if not conflicts:
        lines.append(
            "Zero conflicts were detected among the directed comparison pairs across "
            "versions. One judge per version has no second sheet on the same target, "
            "so this is not a clean bill of the panel's precision; independence is "
            "across directed judge sessions, not a second judge on the same target."
            if _jpv == 1 else
            "No cross-judge conflicts were detected for this round.")
        return "\n".join(lines) + "\n"
    group = None
    for c in conflicts:
        g = "minor" if c.get("severity") == "minor" else "major"
        if g != group:
            group = g
            lines.append("## " + ("Blocking and major conflicts — resolve before citing "
                                  "the panel's numbers" if g == "major" else
                                  "Minor conflicts — process/bookkeeping disagreements"))
            lines.append("")
        lines.append(F"### {c.get('id')} — {c.get('kind')} ({c.get('severity')})")
        lines.append("")
        lines.append(F"- [ ] **Manual check required**: {c.get('manual_check')}")
        lines.append(F"- Comparison: `{c.get('member')}` vs `{c.get('opponent')}`")
        # A string `judges` is one judge, not one character per judge; a
        # malformed scalar is rendered once (F020).
        _judges = c.get("judges")
        if isinstance(_judges, str):
            _judges = [_judges]
        elif not isinstance(_judges, list):
            _judges = []
        lines.append("- Judges: " + ", ".join(F"`{j}`" for j in _judges))
        lines.append(F"- Conflict: {c.get('summary')}")
        evidence = c.get("evidence") or []
        if isinstance(evidence, list) and evidence:
            lines.append("- Evidence:")
            for e in evidence:
                # A malformed evidence member is any JSON value; `.get` on a
                # string aborted the cache-hit re-render (F019).
                if not isinstance(e, dict):
                    continue
                who = F"`{e.get('judge_run')}` " if e.get("judge_run") else ""
                lines.append(F"    - {who}[{e.get('side')}]: {e.get('text')}")
        lines.append("")
    return "\n".join(lines) + "\n"


def write_judge_conflicts_todo(ctx: Ctx) -> Path:
    """`reports/JUDGE_CONFLICTS_TODO.md`: every round's open manual checks."""
    lines = [
        "# Judge conflicts — manual TODO list",
        "",
        F"Root: `{ctx.root}`. Compiled from `reports/round<r>_judge_conflicts.json`.",
        "",
    ]
    total = 0
    unaudited = []
    for r in range(1, ctx.rounds_count() + 1):
        report_path = ctx.reports_dir / F"round{r}_judge_conflicts.json"
        data = read_json(report_path, revive=False, lenient=True)
        if not isinstance(data, dict):
            # A round whose conflict audit produced no JSON is UNKNOWN, not
            # clean: skipping it silently made a failed audit look like a
            # round with no conflicts.
            unaudited.append(r)
            lines.append(F"## Round {r} — NOT AUDITED")
            lines.append("")
            lines.append(F"No readable `reports/{report_path.name}`: the round's cross-judge "
                         "conflict audit produced no report, so its manual checks are "
                         "UNKNOWN, not zero.")
            lines.append("")
            continue
        conflicts, dropped = _conflict_dict_rows(data.get("conflicts"))
        total += len(conflicts)
        counts = data.get("counts")
        # A truthy non-object (`"counts": "x"`) has no `.get`, and crashed the
        # TODO compiler before it could refuse with a code (F65).
        if dropped or not isinstance(counts, dict):
            counts = _judge_conflict_counts(conflicts)
        lines.append(F"## Round {r} — {counts.get('total', len(conflicts))} conflict(s)")
        lines.append("")
        if dropped:
            lines.append(F"Warning: {dropped} malformed conflict row(s) were ignored.")
            lines.append("")
        if not conflicts:
            lines.append("Zero conflicts detected — the directed comparison pairs across "
                         "versions were checked; independence is across directed judge "
                         "sessions, not a second judge on the same target (not a clean bill)."
                         if data.get("judges_per_version") == 1 else "None detected.")
            lines.append("")
            continue
        major = [c for c in conflicts if c.get("severity") != "minor"]
        minor = [c for c in conflicts if c.get("severity") == "minor"]
        if major:
            lines.append("Blocking/major checks (resolve first):")
            lines.append("")
        for c in major:
            lines.append(F"- [ ] **{c.get('id')}** [{c.get('kind')}/{c.get('severity')}] "
                         F"`{c.get('member')}` vs `{c.get('opponent')}` — "
                         F"{c.get('summary')}")
            lines.append(F"      verify: {c.get('manual_check')}")
        if minor:
            lines.append("")
            lines.append(F"Minor process/bookkeeping checks ({len(minor)}):")
            lines.append("")
        for c in minor:
            lines.append(F"- [ ] **{c.get('id')}** [{c.get('kind')}/{c.get('severity')}] "
                         F"`{c.get('member')}` vs `{c.get('opponent')}` — "
                         F"{c.get('summary')}")
            lines.append(F"      verify: {c.get('manual_check')}")
        lines.append("")
    if unaudited:
        lines.append(F"**WARNING: round(s) {', '.join(str(x) for x in unaudited)} were NOT "
                     "audited — their manual checks are unknown.**")
        lines.append("")
    audited = max(0, ctx.rounds_count() - len(unaudited))
    lines.append(F"**{total} manual check(s) across {audited} audited round(s).**")
    p = ctx.reports_dir / "JUDGE_CONFLICTS_TODO.md"
    write_text_atomic(p, "\n".join(lines) + "\n")
    return p


def _judge_conflict_rules_fingerprint() -> str:
    """A hash of the code and constants that turn opinions into conflicts.

    The report cache used to key only on the opinions, so a pipeline update that
    changed the detector's rules silently reused the old report (F027). Hashing
    the detector's own source (and the constants it reads) makes the cache key
    see that change without a hand-maintained version to forget to bump.
    """
    import inspect

    pieces = [VERSION, repr(JUDGE_CONFLICT_KINDS), repr(JUDGE_CONFLICT_SEVERITIES),
              repr(sorted(_JUDGE_CONFLICT_SEV_RANK.items())),
              repr(sorted(_JUDGE_CONFLICT_STOPWORDS)),
              # The manual_check text is copied verbatim into the report, so a
              # fixed instruction must invalidate the cached report too (F114).
              repr(sorted(_JUDGE_CONFLICT_MANUAL.items())),
              _JUDGE_CONFLICT_TOKEN_RE.pattern, _JUDGE_CONFLICT_NUMBER_RE.pattern,
              _SMALL_COUNT_BEFORE_RE.pattern, _SMALL_COUNT_NOUN_RE.pattern]
    for fn in (detect_round_judge_conflicts, _merge_judge_conflicts,
               _conflict_numbers, _conflict_tokens, _conflict_similarity,
               _conflict_item_text, _conflict_item_cell, _conflict_item_severity,
               _conflict_items_similar, _small_integer_is_count):
        try:
            pieces.append(inspect.getsource(fn))
        except (OSError, TypeError):
            # A frozen/zip-loaded copy may not expose its source; the function's
            # name still separates the rule set, and VERSION moves with a release.
            pieces.append(getattr(fn, "__name__", "?"))
    return hashlib.sha256("\0".join(pieces).encode("utf-8")).hexdigest()


def write_round_judge_conflicts(ctx: Ctx, r: int, agg: dict = None, agent_cmd: list = None,
                                timeout: int = None, use_agent: bool = True,
                                force: bool = False) -> dict:
    """Audit one round's judge sheets and write the manual-check files.

    Deterministic conflicts are always computed.  When `agent_cmd` is given (and
    `use_agent` is true), the optional LLM auditor runs in
    `reports/conflict_check_round<r>/` and its schema-checked conflicts are
    merged.  Re-running with the same judge sheets is a no-op unless `force` is
    set, so `run` and `decide` do not pay for the agent twice.
    """
    r = int(r)
    round_field = [str(v) for v in ((agg or {}).get("field")
                                    or ctx.round_rec(r).get("field") or [])]
    coverage = {}
    opinions = round_judge_opinions(ctx, r, field=round_field, coverage=coverage)
    # Never certify an empty audit as "0 conflicts": a root whose judge sheets
    # are done but whose directed comparisons cannot be extracted (missing
    # field / label_map / scores) must fail loudly instead of writing the same
    # report as a panel that genuinely agreed.  The 2026-10-06 regression in
    # `run` did exactly that: the round's `field` was not written yet, every
    # comparison was dropped, and a full 16-sheet panel was reported clean.
    if not opinions:
        done_sheets = [rec for rec in ctx.runs(kind="judge", round_no=r)
                       if rec.get("status") == "done"]
        if done_sheets:
            raise RuntimeError(
                F"round {r}: {len(done_sheets)} judge sheet(s) are done but no "
                F"directed comparison could be extracted (field carries "
                F"{len(round_field)} member(s); check the runs' scores/label_map); "
                F"refusing to write a 0-conflict report from an empty audit input")
    # A PARTIAL extraction is the same silent-coverage lie one step smaller: a
    # few readable comparisons used to be written as a complete audit while the
    # dropped sheets/comparisons went uncounted (F028). Refuse a short
    # extraction; out-of-field comparisons are not applicable, not a gap.
    if not coverage.get("complete", True):
        raise RuntimeError(
            F"round {r}: only {coverage.get('comparisons_extracted')} of "
            F"{coverage.get('comparisons_listed')} listed directed comparison(s) could be "
            F"audited (dropped: {coverage.get('dropped')}; "
            F"{coverage.get('sheets_unreadable')} unreadable in-field sheet(s)); refusing to "
            F"write a PARTIAL conflict report as if the panel were fully audited")
    mechanical = detect_round_judge_conflicts(opinions)
    payload = {
        "run": ctx.root.name, "round": r, "generated": utcnow(),
        "field": round_field,
        "opinions": opinions, "candidate_conflicts": mechanical,
        "coverage": coverage,
    }
    rules_fingerprint = _judge_conflict_rules_fingerprint()
    fingerprint = hashlib.sha256(
        json.dumps({"opinions": _json_safe(opinions),
                    "detector": VERSION,
                    "rules": rules_fingerprint},
                   sort_keys=True, ensure_ascii=False)
        .encode("utf-8")).hexdigest()[:16]
    json_path = ctx.reports_dir / F"round{r}_judge_conflicts.json"
    existing = read_json(json_path, revive=False, lenient=True)
    agent_info = {"used": False, "reason": "no agent backend"}
    if isinstance(existing, dict) and existing.get("input_fingerprint") == fingerprint \
            and not force:
        _existing_agent = existing.get("agent")
        already_llm = (bool(_existing_agent.get("ok"))
                       if isinstance(_existing_agent, dict) else False)
        if not (agent_cmd and use_agent and not already_llm):
            # The JSON may survive while its sibling .md was deleted (or never
            # written by an interrupted run); callers print the .md path as a
            # produced artifact. Rewrite both from the stored report, as the
            # defect-audit reuse path does, instead of returning a cache hit
            # that leaves the printed TODO file absent (F111).
            write_json_atomic(json_path, existing)
            write_text_atomic(ctx.reports_dir / F"round{r}_judge_conflicts.md",
                              judge_conflicts_markdown(existing))
            return existing
    llm_conflicts = []
    if agent_cmd and use_agent:
        try:
            llm_conflicts, agent_info = run_judge_conflict_agent(
                ctx, r, payload, agent_cmd, timeout=timeout)
        except Exception as e:                                       # noqa: BLE001
            agent_info = {"used": False, "error": F"{type(e).__name__}: {e}"}
    conflicts = _merge_judge_conflicts(mechanical, llm_conflicts)
    for i, c in enumerate(conflicts, 1):
        c["id"] = F"C{r}-{i:03d}"
    counts = _judge_conflict_counts(conflicts)
    data = {
        "run": ctx.root.name, "round": r, "generated": utcnow(),
        "input_fingerprint": fingerprint,
        "detector": VERSION,
        "rules_fingerprint": rules_fingerprint,
        "coverage": coverage,
        # Judges per VERSION, not judge runs in total: a per-comparison conflict
        # needs at least two independent sheets for the same pair, so a
        # single-judge panel cannot assert "0 conflicts" (2026-12-13).
        "judges_per_version": _judges_per_version_of(ctx, r),
        "judges": sorted({o.get("judge_run") for o in opinions if o.get("judge_run")}),
        "opinions": len(opinions),
        "counts": counts, "conflicts": conflicts,
        "agent": agent_info,
    }
    write_json_atomic(json_path, data)
    write_text_atomic(ctx.reports_dir / F"round{r}_judge_conflicts.md",
                      judge_conflicts_markdown(data))
    return data


PAPER_CONFLICT_AGENT_ENV = "PAPER_CONFLICT_AGENT_CMD"


def _conflict_agent_cmd_from_env(name: str):
    """Parse a JSON argv list from `name` (None when unset or invalid)."""
    raw = os.environ.get(name)
    if not raw:
        return None
    try:
        argv = json.loads(raw)
    except json.JSONDecodeError:
        print(F"[conflicts] WARNING: {name} is not a JSON argv list; ignoring it")
        return None
    if not isinstance(argv, list) or not argv:
        print(F"[conflicts] WARNING: {name} must be a non-empty JSON argv list; ignoring it")
        return None
    return [str(x) for x in argv]


#: How long the login probe may take (seconds).  It runs once per auxiliary
#: audit, BEFORE any stage budget is committed to the backend.
BACKEND_PROBE_TIMEOUT = 20

#: The one shipped preset whose CLI reports a login state on demand.  Every
#: other preset is used exactly as configured; nothing else is probed.
_BACKEND_PROBE_BINARIES = frozenset({"codex", "codex.exe"})


def _backend_probe_target(cmd):
    """(executable, label) whose login state must be checked, or (None, "").

    A direct `codex` argv is probed as before. The shipped adapters hide the
    harness in their own flags: `paper_model_agent.py --harness gpt-codex` and
    the qwen/dots adapters' default route EXEC `codex`, so a logged-out codex
    behind them can still block for the whole stage budget. Resolve the
    adapter's effective harness and probe codex for it.
    """
    argv = [str(x) for x in (cmd or [])]
    if not argv:
        return None, ""
    exe = os.path.basename(argv[0]).lower()
    if exe in _BACKEND_PROBE_BINARIES:
        return argv[0], exe
    try:
        harness = str((effective_agent_model(argv) or {}).get("harness") or "")
    except Exception:                                                # noqa: BLE001
        harness = ""
    if harness == "gpt-codex":
        return "codex", "codex"
    return None, ""


def _agent_backend_problem(cmd, timeout: int = None) -> str:
    """A short reason this CLI cannot serve a session, or "" when it can.

    `shutil.which` only proves the CLI is INSTALLED.  A logged-out codex is
    installed, and `codex exec` then blocks for the WHOLE stage budget while it
    retries an authentication refresh instead of failing: on 2026-12-11 the LLM
    defect audit spent its full 14400 s on a `Not logged in` codex (twice, on
    two roots) and the round could only continue after the timeout.  That audit
    is ON by default, so an unusable backend has to be refused in the first
    second, not discovered after four hours.

    Only codex is probed (`codex login status`); a probe that cannot complete
    counts as unusable, because an unverifiable backend must not be handed a
    stage budget.
    """
    target, exe = _backend_probe_target(cmd)
    if not target:
        return ""
    seconds = BACKEND_PROBE_TIMEOUT if timeout is None else int(timeout)
    try:
        probe = subprocess.run([target, "login", "status"],
                               stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=seconds)
    except (OSError, subprocess.SubprocessError) as exc:
        return (f"the {exe} CLI login state could not be checked ({exc}), so it is "
                f"treated as unusable")
    text = "\n".join(x for x in (probe.stdout or "", probe.stderr or "") if x)
    if probe.returncode == 0 and "not logged in" not in text.lower():
        return ""
    # Skip the CLI's own stderr banner (a read-only-FS warning) and the verdict
    # itself: the reason above already says "NOT logged in".
    detail = next((line.strip() for line in text.splitlines()
                   if line.strip() and "path aliases" not in line.lower()
                   and "not logged in" not in line.lower()), "")
    return f"the {exe} CLI is NOT logged in" + (f" ({detail})" if detail else "")


def _conflict_cmd_usable(cmd) -> bool:
    if not cmd:
        return False
    if shutil.which(str(cmd[0])) is None:
        print(F"[conflicts] note: agent executable {cmd[0]!r} is not on PATH; running the "
              F"deterministic conflict check only")
        return False
    return True


def _looks_like_preset_cmd(cmd) -> bool:
    """True for a shipped preset's CLI invocation (not a stub or wrapper).

    The binaries are the preset table's own (codex/claude/dsh, see
    AGENT_PRESET_BINARIES): a test stub or a foreign tool reached through
    --agent-cmd/PAPER_AGENT_CMD must not be handed a second protocol (the defect
    audit) uninvited.
    """
    try:
        return bool(cmd) and os.path.basename(str(cmd[0])).lower() in AGENT_PRESET_BINARIES
    except Exception:                                                # noqa: BLE001
        return False


def same_backend_cmd(judge_cmd) -> list:
    """The judge panel's own argv, rewound to a FRESH session (None when not one).

    One run drives every agent session at ONE harness and model (2026-12-11): an
    auxiliary audit that resolves its own default backend silently depends on a
    SECOND CLI with its own login, quota and model, while the panel and every
    writing stage run the run's configured agent.  The judge argv is reused
    as-is -- `_write_fresh_command` drops only the continuation flags, so the
    audit is a fresh, independent session and never a continuation of a judge.

    Nothing is probed here: backend RESOLUTION stays free of machine state (a
    test can resolve the same answer on any host).  An unusable backend is
    refused at launch instead, in the first second, by `_agent_backend_problem`.
    """
    if not _looks_like_preset_cmd(judge_cmd):
        return None
    try:
        argv = [str(x) for x in judge_cmd]
    except Exception:                                                # noqa: BLE001
        return None
    # A preset whose argv NEEDS a subcommand (`codex exec`, `dsh --profile`,
    # `claude --print`) is not replayable as the bare binary: a legacy root's
    # `judge` field holds only argv[0]. The shipped one-element adapters (qwen/
    # dots) do take the prompt without a subcommand and stay usable.
    if len(argv) < 2:
        one_element = {os.path.basename(str(v[0])).lower()
                       for v in AGENT_PRESETS.values() if v and len(v) == 1}
        if os.path.basename(argv[0]).lower() not in one_element:
            return None
    try:
        return _write_fresh_command(argv)
    except Exception:                                                # noqa: BLE001
        return None


def resolve_round_audit_cmd(conflict_cmd, conflict_agent: bool, judge_cmd,
                            judge_manual: bool, recorded: dict):
    """(cmd, source) for ONE round's conflict audit (see drive_round).

    The LLM conflict pass is OFF by default (2026-10-06): it runs only when the
    operator asks for it THIS invocation -- --conflict-agent / --conflict-agent-cmd
    on run/run-decide/decide, or PAPER_CONFLICT_AGENT_CMD.  A recorded backend is
    still recorded (state.json -> conflict_agent) for diagnostics, but it no
    longer turns the auditor back on in a later command; `judge_cmd`,
    `judge_manual` and `recorded` are kept in the signature for compatibility
    with the call sites and the test suite.
    """
    if not conflict_agent:
        return None, "disabled"
    if conflict_cmd is not None:
        return conflict_cmd, "conflict-agent"
    dedicated = _conflict_agent_cmd_from_env(PAPER_CONFLICT_AGENT_ENV)
    if dedicated and _conflict_cmd_usable(dedicated):
        return dedicated, "conflict-agent-env"
    return None, "mechanical-default"


def default_conflict_agent_cmd():
    """The lightweight default backend for the conflict audit (None when unusable).

    PAPER_CONFLICT_AGENT_CMD (point it at a cheap CLI/model) wins, then the
    `codex-lite` preset (codex at low reasoning effort); PAPER_AGENT_CMD is only
    the fallback when no lightweight codex is available, so pointing the
    production agent at a heavy model does not make the audit heavy.  Never
    raises: an unusable backend returns None so the mechanical pass carries on.
    """
    cmd = _conflict_agent_cmd_from_env(PAPER_CONFLICT_AGENT_ENV)
    if cmd:
        return cmd if _conflict_cmd_usable(cmd) else None
    try:
        cmd = resolve_agent_cmd("codex-lite", None, use_env=False)
    except SystemExit:
        cmd = None
    if cmd and _conflict_cmd_usable(cmd):
        return cmd
    cmd = _conflict_agent_cmd_from_env("PAPER_AGENT_CMD")
    return cmd if (cmd and _conflict_cmd_usable(cmd)) else None


def conflict_agent_cmd_from_args(args, ctx: Ctx = None) -> list:
    """The LLM backend for the conflict audit (None = mechanical check only).

    OFF by default (2026-10-06): `decide` (and the `conflicts` command, which has
    its own resolver) runs the LLM pass only when the operator asks for it this
    invocation -- --conflict-agent / --conflict-agent-cmd, or the audit-specific
    PAPER_CONFLICT_AGENT_CMD.  The backend `run` recorded is diagnostic only and
    never turns the auditor back on by itself.  --no-conflict-agent and
    --conflict-agent manual keep the deterministic pass only.
    """
    if getattr(args, "no_conflict_agent", False):
        return None
    explicit = getattr(args, "conflict_agent_cmd", None)
    agent = getattr(args, "conflict_agent", None)
    cmd = None
    if explicit:
        try:
            cmd = resolve_agent_cmd(agent or "codex-lite", explicit)
        except SystemExit:
            print("[conflicts] WARNING: --conflict-agent-cmd could not be resolved; running the "
                  "deterministic conflict check only")
            return None
    elif agent == "manual":
        return None
    elif agent:
        try:
            cmd = resolve_agent_cmd(agent, getattr(args, "agent_cmd", None))
        except SystemExit:
            cmd = None
    else:
        # Only the audit-specific environment variable can turn the pass on
        # without a flag; the recorded backend stays diagnostic.
        cmd = _conflict_agent_cmd_from_env(PAPER_CONFLICT_AGENT_ENV)
        if cmd is not None and not _conflict_cmd_usable(cmd):
            cmd = None
    if not cmd or not _conflict_cmd_usable(cmd):
        return None
    return [str(x) for x in cmd]


def conflict_cmd_for_command(args, ctx: Ctx = None) -> list:
    """The LLM backend for the standalone `conflicts` command (None = off).

    Its parser defaults `--agent` to "manual" (the LLM conflict pass is OFF by
    default), so an explicit ask is any of: --conflict-agent-cmd / --agent-cmd,
    --conflict-agent <preset>, PAPER_CONFLICT_AGENT_CMD, or a non-manual --agent.
    `--no-agent` and `--conflict-agent manual` keep the deterministic pass, and
    the backend `run` recorded is diagnostic only (never re-enables the pass).
    """
    if getattr(args, "no_agent", False):
        return None
    explicit = getattr(args, "conflict_agent_cmd", None) or getattr(args, "agent_cmd", None)
    choice = getattr(args, "conflict_agent", None)
    agent = getattr(args, "agent", None)
    cmd = None
    if explicit:
        try:
            cmd = resolve_agent_cmd(choice or agent or "codex-lite", explicit)
        except SystemExit:
            cmd = None
    elif choice == "manual":
        cmd = None
    elif choice:
        try:
            cmd = resolve_agent_cmd(choice, None, use_env=False)
        except SystemExit:
            cmd = None
    else:
        cmd = _conflict_agent_cmd_from_env(PAPER_CONFLICT_AGENT_ENV)
        if cmd is not None and not _conflict_cmd_usable(cmd):
            cmd = None
        if cmd is None and agent and agent != "manual":
            # `conflicts --agent <preset>` is itself an explicit ask.
            try:
                cmd = resolve_agent_cmd(agent, None, use_env=False)
            except SystemExit:
                cmd = None
    if not cmd or not _conflict_cmd_usable(cmd):
        return None
    return [str(x) for x in cmd]


def cmd_conflicts(args) -> None:
    """`conflicts`: audit every round's judge panels and write the manual TODO list."""
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    # `conflicts` is the one staged-audit command that accepts `--timeout`
    # without going through `_timeout_seconds` (conform/add-venue/the template
    # stage do). F10 now honours the requested value, so a negative one reaches
    # `communicate(timeout=-1)` and every session dies instantly as a bogus
    # "TIMEOUT after -1s"; refuse it here, the same usage error the `run` path
    # and `_timeout_seconds` raise (F12's non-negative invariant).
    if getattr(args, "timeout", None) is not None and args.timeout < 0:
        die("--timeout must be a non-negative number of seconds", code=2)
    with ctx.lock("conflicts"):
        if getattr(args, "round", None) is not None \
                and not (1 <= int(args.round) <= ctx.rounds_count()):
            die(F"--round must be in 1..{ctx.rounds_count()} (got {args.round})")
        cmd = conflict_cmd_for_command(args, ctx)
        print("[conflicts] audit backend: "
              + (" ".join(cmd) if cmd else "none (deterministic check only)"))
        rounds = ([int(args.round)] if getattr(args, "round", None)
                  else [r for r in range(1, ctx.rounds_count() + 1)
                        # A DONE judge sheet is the entry condition, not the
                        # extraction: a round whose comparisons cannot be read
                        # must reach write_round_judge_conflicts' empty-audit
                        # guard instead of disappearing as "nothing to audit".
                        if any(rec.get("status") == "done"
                               for rec in ctx.runs(kind="judge", round_no=r))])
        if not rounds:
            print("[conflicts] no round with judge sheets; nothing to audit")
            return
        failed = []
        for r in rounds:
            try:
                data = write_round_judge_conflicts(
                    ctx, r, agent_cmd=cmd, timeout=getattr(args, "timeout", None),
                    force=bool(getattr(args, "force", False)))
            except Exception as e:                                   # noqa: BLE001
                failed.append(r)
                print(F"[conflicts] round {r}: the audit could not run: "
                      F"{type(e).__name__}: {e}")
                continue
            counts = data.get("counts") or {}
            print(F"[conflicts] round {r}: {counts.get('total', 0)} conflict(s) "
                  F"({counts.get('blocker', 0)} blocker, {counts.get('major', 0)} major, "
                  F"{counts.get('minor', 0)} minor) -> "
                  F"reports/round{r}_judge_conflicts.md")
        p = write_judge_conflicts_todo(ctx)
        print(F"[conflicts] manual TODO list -> {p.relative_to(ctx.root).as_posix()}")
        if failed:
            die(F"the conflict audit failed for round(s) "
                F"{', '.join(str(x) for x in failed)}; no fresh report was written "
                F"for them (see the message above)")


# The columns of the round's REVIEW-FINDINGS list: the review pass's own frozen
# findings (reports/round<r>_review/findings.json + findings_extra.json),
# flattened to one row per finding with the verbal description the review wrote.
# The judge-panel defect list (round<r>_defects.csv) answers "which defects does
# each VERSION carry"; this file answers "what did the ROUND's review report",
# with the finding id the revision ledger and the audit dispositions use.
REVIEW_FINDINGS_FIELDS = ("run", "round", "finding_id", "source", "category", "check",
                          "severity", "status", "location", "evidence", "explanation")
REVIEW_FINDINGS_SOURCES = (("findings.json", "review"), ("findings_extra.json", "discovery"))


def review_findings_rows(ctx: Ctx, r: int) -> list:
    """The archived review findings of one round, flattened ([] when none).

    A malformed archive raises OSError instead of reading as "no findings": the
    caller writes a header-only CSV whose shape means "nothing was reviewed",
    so a shape violation must not be presented as a clean empty review (F118).
    An id-keyed mapping is the one recoverable shape and is read by its values.
    """
    arch = ctx.reports_dir / f"round{int(r)}_review"
    rows = []
    for name, source in REVIEW_FINDINGS_SOURCES:
        path = arch / name
        data = read_json(path, revive=False, lenient=True)
        if not isinstance(data, dict):
            if path.is_file():
                raise OSError(F"archived review {path} is not a JSON object; refusing to "
                              "report it as 'no findings'")
            continue
        raw = data.get("findings")
        if isinstance(raw, dict):
            entries = []
            for key, f in raw.items():
                if not isinstance(f, dict):
                    continue
                item = dict(f)
                if item.get("id") in (None, ""):
                    item["id"] = str(key)
                entries.append(item)
        elif isinstance(raw, list):
            entries = raw
        elif raw is None:
            entries = []
        else:
            raise OSError(F"archived review {path}: 'findings' is "
                          F"{type(raw).__name__}, not an array; refusing to report it "
                          "as 'no findings'")
        for f in entries:
            if not isinstance(f, dict):
                continue
            rows.append({
                "run": ctx.root.name, "round": int(r),
                "finding_id": str(f.get("id") or ""), "source": source,
                "category": f.get("category"), "check": str(f.get("check") or ""),
                "severity": str(f.get("severity") or ""),
                "status": str(f.get("status") or ""),
                "location": str(f.get("location") or ""),
                "evidence": str(f.get("evidence") or ""),
                "explanation": str(f.get("explanation") or "")})
    return rows


def write_round_review_findings(ctx: Ctx, r: int) -> Path:
    """`reports/round<r>_review_findings.csv`: the review's findings, one row each.

    Written from the ARCHIVED review deliverables (the round's review is archived
    beside it), so it works for a round whose sandbox was already pruned; a
    round with no archived review writes a header-only file (the file's shape is
    stable, and an empty file is the honest "nothing was reviewed").
    """
    rows = review_findings_rows(ctx, r)
    p = ctx.reports_dir / f"round{int(r)}_review_findings.csv"
    return write_csv_atomic(p, REVIEW_FINDINGS_FIELDS, rows)


def _csv_data_rows(path: Path) -> int:
    """Data rows in a written CSV (0 when unreadable); the header is not a row."""
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return max(0, sum(1 for _ in csv.reader(f)) - 1)
    except (OSError, UnicodeDecodeError, csv.Error):
        return 0


ISSUE_MATRIX_META_FIELDS = ("run", "round", "version")


def issue_matrix_rows(ctx: Ctx, r: int, agg: dict) -> tuple:
    """(cell names, rows) for the NON-cumulative severity_tier_category matrix."""
    field = [str(v) for v in (agg.get("field") or [])]
    census = agg.get("issue_census") or {}
    names, matrix, _cum = issue_matrix_and_cumulative(census, field)
    rows = []
    for vid in field:
        row = {"run": ctx.root.name, "round": int(r), "version": vid}
        if not _census_row_measured(_census_row(vid, census)):
            # A member with no MEASURED census row must not be published as a
            # measured, defect-free row of zeros: the ranking treats it as
            # missing evidence, and the durable CSV/report must say the same
            # (F05).
            row.update({name: "-" for name in names})
        else:
            row.update({name: matrix[str(vid)][i] for i, name in enumerate(names)})
        rows.append(row)
    return names, rows


def issue_cumulative_rows(ctx: Ctx, r: int, agg: dict) -> tuple:
    """(cell names, rows) for the PREFIX-SUM severity_tier_category matrix."""
    field = [str(v) for v in (agg.get("field") or [])]
    census = agg.get("issue_census") or {}
    names, _matrix, cumulative = issue_matrix_and_cumulative(census, field)
    rows = []
    for vid in field:
        row = {"run": ctx.root.name, "round": int(r), "version": vid}
        if not _census_row_measured(_census_row(vid, census)):
            row.update({name: "-" for name in names})
        else:
            row.update({name: cumulative[str(vid)][i] for i, name in enumerate(names)})
        rows.append(row)
    return names, rows


def _write_issue_matrix_file(path: Path, names: list, rows: list) -> Path:
    return write_csv_atomic(path, list(ISSUE_MATRIX_META_FIELDS) + list(names), rows)


def write_round_issue_matrix(ctx: Ctx, r: int, agg: dict = None,
                             name: str = None) -> Path:
    """`reports/round<r>_issue_matrix.csv` (fileA): rows = versions, columns =
    the severity_tier_category cells in canonical order, values = the reported
    defect counts per cell (peer/own as separate cells). The lattice uses the
    SAME four severity rungs as the long-form census (fatal, critical, major,
    minor; 48 cells), so every artifact speaks one vocabulary."""
    r, agg = _issue_file_agg(ctx, r, agg)
    names, rows = issue_matrix_rows(ctx, r, agg)
    return _write_issue_matrix_file(
        ctx.reports_dir / (name or f"round{r}_issue_matrix.csv"), names, rows)


def write_round_issue_cumulative(ctx: Ctx, r: int, agg: dict = None,
                                 name: str = None) -> Path:
    """`reports/round<r>_issue_cumulative.csv`: the PREFIX SUMS of fileA, same
    rows and columns: cell k holds the cumulative defect count over the first k
    cells of the canonical order."""
    r, agg = _issue_file_agg(ctx, r, agg)
    names, rows = issue_cumulative_rows(ctx, r, agg)
    return _write_issue_matrix_file(
        ctx.reports_dir / (name or f"round{r}_issue_cumulative.csv"), names, rows)


def dedup_audit_payload(ctx: Ctx, r: int, agg: dict) -> dict:
    """The machine-readable record of one round's cross-sheet merges."""
    census = agg.get("issue_census") or {}
    merges = []
    for vid in agg.get("field") or []:
        merges.extend(list((census.get(str(vid)) or {}).get("dedup_audit") or []))
    # The AGGREGATION's own mode, not today's config: a round decided (or
    # re-decided) under an earlier `--dedup-mode` must keep the policy that
    # produced the merges this file documents. `agg` carries it from
    # aggregate_round; fall back to the live config only for a legacy payload
    # with no recorded mode.
    mode = agg.get("dedup_mode") or dedup_mode_of(ctx)
    return {"run": ctx.root.name, "round": int(r),
            "mode": mode,
            "min_words": DEDUP_MIN_WORDS,
            "fuzzy_threshold": DEDUP_FUZZY_THRESHOLD,
            "merged_rows": len(merges),
            "merges": merges}


def write_round_dedup_audit(ctx: Ctx, r: int, agg: dict = None,
                            name: str = None) -> Path:
    """`reports/round<r>_dedup_audit.json`: every merge the default `location` mode made.

    One record per merged row (version, source, session, defect class, line,
    excerpt, and the kept row's session/excerpt), so an operator can audit the
    fuzzy step by hand. The file is written for every mode -- the opt-in `off`
    mode carries zero merges -- so the report shape does not change with the mode.
    """
    r, agg = _issue_file_agg(ctx, r, agg)
    p = ctx.reports_dir / (name or f"round{r}_dedup_audit.json")
    write_json_atomic(p, dedup_audit_payload(ctx, r, agg))
    return p


# The per-round census table's columns (DECISION_REPORT.md). The tier columns
# are totals over severities and the severity columns are totals over tiers, so
# the two blocks overlap on purpose: one answers "what is left and where", the
# other "how bad is it". The severity columns follow the RANKING's rung order
# (fatal, critical, major, minor -- the walk order), not the judge's weakest-
# first `SEVERITIES` vocabulary, so the table reads like the key it feeds.
ISSUE_CENSUS_TABLE_HEAD = (["member"] + list(BASIS_TIERS) + list(SEVERITY_TIE_ORDER)
                           + ["own/peer", "per session", "sessions o/p/expected"])


def issue_census_table(agg: dict) -> list:
    """The reported census rows (one per field member) for DECISION_REPORT.md."""
    census = agg.get("issue_census") or {}
    rows = []
    for vid in agg.get("field") or []:
        c = census.get(vid) or {}
        if not _census_row_measured(c):
            # An absent (or present-but-empty) census is MISSING EVIDENCE. It
            # used to render every tier/severity as "0" and own/peer as "0/0",
            # stating an unmeasured member was measured and defect-free (F05).
            rows.append([vid]
                        + ["-"] * (len(BASIS_TIERS) + len(SEVERITY_TIE_ORDER))
                        + ["-/-", "-", "-"])
            continue
        tiers = c.get("tiers") or {}
        sevs = c.get("severities") or {}
        rows.append([vid]
                    + [str((tiers.get(t) or {}).get("total", 0)) for t in BASIS_TIERS]
                    + [str((sevs.get(s) or {}).get("total", 0)) for s in SEVERITY_TIE_ORDER]
                    + [f"{c.get('own', 0)}/{c.get('peer', 0)}",
                       (f"{c.get('per_session'):g}" if c.get("per_session") is not None else "-"),
                       f"{c.get('own_sessions')}/{c.get('peer_sessions')}/"
                       f"{c.get('sessions_expected')}"])
    return rows


def backfill_round_raw_scores(ctx: Ctx) -> list:
    """Write the round report files (`raw_scores`, `issue_census`, `defects`, ...).

    A round decided before this report existed (or by an older copy of the
    pipeline) still has its judge sheets in state, so re-aggregating it costs one
    re-read and hands the operator the same file every later round gets
    automatically -- including `reports/round<r>_defects.csv`, the census's long
    form (every defect mention with its version, source, class, severity and the
    sheet's own evidence sentence). Only MISSING files are written -- the
    run-time writer owns the content of the rest.
    """
    out = []
    for r in range(1, ctx.rounds_count() + 1):
        rec = ctx.round_rec(r)
        if rec.get("status") != "done" or not (rec.get("field") or []):
            continue
        _plan = rec.get("plan")
        # `Ctx.load` does not validate `plan`: a scalar here is a damaged record,
        # not an AttributeError during `run` setup (F32).
        plan = _plan if isinstance(_plan, dict) else {}
        if rec.get("auto_promoted") or plan.get("champion_select") not in (
                None, "judge"):
            # An auto-promoted round has no judge sheets: aggregating it would
            # write empty score/census files that look like a scored panel.
            continue
        for name, writer in ((f"round{r}_raw_scores.csv", write_round_raw_scores),
                             (f"round{r}_issue_census.csv", write_round_issue_census),
                             (f"round{r}_issue_matrix.csv", write_round_issue_matrix),
                             (f"round{r}_issue_cumulative.csv", write_round_issue_cumulative),
                             (f"round{r}_dedup_audit.json", write_round_dedup_audit),
                             (f"round{r}_defects.csv", write_round_defects)):
            if (ctx.reports_dir / name).is_file():
                continue
            try:
                out.append(writer(ctx, r))
            except Exception as e:                               # noqa: BLE001
                print(f"[run] r{r} WARNING: could not write reports/{name}: {e}")
        # The review's own finding list (verbal descriptions included) is only
        # written when the round actually has an archived review. A header-only
        # CSV can also be the residue of a malformed archive, so re-derive it
        # when the archive now yields rows (F118): an empty file must not
        # suppress every later regeneration.
        review_csv = ctx.reports_dir / f"round{r}_review_findings.csv"
        has_review = any((ctx.reports_dir / f"round{r}_review" / name).is_file()
                         for name, _src in REVIEW_FINDINGS_SOURCES)
        if has_review:
            need = not review_csv.is_file()
            if not need and _csv_data_rows(review_csv) == 0:
                try:
                    need = bool(review_findings_rows(ctx, r))
                except Exception as e:                           # noqa: BLE001
                    print(f"[run] r{r} WARNING: could not read the archived review: {e}")
                    need = False
            if need:
                try:
                    out.append(write_round_review_findings(ctx, r))
                except Exception as e:                           # noqa: BLE001
                    print(f"[run] r{r} WARNING: could not write "
                          f"reports/round{r}_review_findings.csv: {e}")
    if out:
        print("[run] raw scores written for round(s) decided before this report existed: "
              + ", ".join(f"reports/{p.name}" for p in out))
    return out


def _score_model_floor(ctx, floor) -> int:
    """The RECORDED floor when usable, else the live config (as select_champion does)."""
    if floor is None:
        return tiebreak_defect_floor_of(ctx)
    try:
        return max(0, int(floor))
    except (TypeError, ValueError, OverflowError):
        # JSON `Infinity`/`1e400` revives as inf and int(inf) raises
        # OverflowError; a recorded non-finite floor must fall back to the
        # live config, exactly as the sibling readers already do.
        return tiebreak_defect_floor_of(ctx)


def score_model_doc(ctx=None, floor=None, dedup=None, rule=None) -> dict:
    """The machine-readable description of how a round is scored and ranked.

    Factored out of build_decision_report so the score model is one object with
    one definition (decision.json, the report and the tests all read it) instead
    of a dict literal buried in a larger literal.

    `floor`/`dedup` are the values the decision ACTUALLY ranked with (a
    re-derived round's RECORDED floor/dedup mode). When omitted (the pure
    documentation call) they fall back to the live configuration; a decision
    must pass them, or a later config edit makes decision.json's score_model
    contradict the ranking it describes (F029).
    """
    return {
        "scores_per_version": "2*judges*(|field|-1) "
                              "(= 4*(|field|-1) at the default 2 judges)",
        "scale": [SCORE_MIN, SCORE_MAX],
        "scale_note": "bounded by design: the production panel used -3..+3 and never +-4, so "
                      "widening the range would add unused rungs; the graded basis below is what "
                      "anchors the existing ones",
        "judge_contract": JUDGE_CONTRACT_VERSION,
        "graded_basis": {
            "tiers": list(BASIS_TIERS),
            "severities": list(SEVERITIES),
            "rules": ["the six tiers are compared LEXICOGRAPHICALLY in the priority order; the "
                      "FIRST tier whose net is not zero decides the comparison, and no "
                      "lower-priority tier can offset it",
                      "rows weigh minor 1 / major 2 / critical 3 / fatal 4; resolved add, "
                      "introduced subtract; the deciding tier's net is capped at +-4",
                      "the magnitude is bounded by the deciding tier's own rows: MINOR-only <= 2, "
                      "a MAJOR row reaches 3, a CRITICAL/FATAL row reaches 4",
                      "a non-zero score needs a ledger item on its own side in the deciding tier",
                      "|score| >= 3 needs a MAJOR/CRITICAL/FATAL item there, and |score| = 4 a "
                      "CRITICAL/FATAL one",
                      "a length/caption row (`M18`/`M19`) is a formatting-tier MINOR row: length "
                      "moves a comparison by at most +-1 and is never a scoring tier",
                      "every comparison carries a `checks` disposition for every frozen check id",
                      "the integer is checked against its own ledger, and a contradicting sheet "
                      "fails its run"],
            "legacy_policy": "sheets from sandboxes materialized before the contract are "
                             "accepted with a warning and counted as uncalibrated; they are "
                             "never silently mixed into a calibrated panel"},
        "ranking": "the v2 PAIRWISE defects@k comparator LEADS: for each pair (A,B), when "
                   "both defect totals are >= the configured k (`tiebreak_defect_floor`), "
                   "compare the ORDERED per-cell reported defect census over the canonical "
                   "severity_tier_category cells (fatal -> critical -> major -> minor, tier by "
                   "tier in scoring priority order, peer before own) up to K = "
                   "max(kth_defect_cell(A,k), kth_defect_cell(B,k)); if that prefix ties, "
                   "compare the full defect totals; when the pair is below k, compare the full "
                   "defect totals; then the median of the flat directed-score list, the "
                   "arithmetic mean, the IQR and the content digest; an exact "
                   "(median, mean, IQR) tie still keeps the incumbent base",
        "cross_round_comparability": "per-round champion statistics come from different panels "
                                     "and different fields and are NOT comparable across rounds; "
                                     "the vs_base margin of the final round is the only paired "
                                     "statement the decision supports",
        "anti_regression_tolerance": VS_ORIGINAL_TOLERANCE,
        "anti_regression_rule": f"{rule or vs_original_rule_of(ctx)} (setup --vs-original-rule "
                                f"median|sign; the rule this root actually applies); "
                                f"the sign rule fails only when the exact one-sided sign test "
                                f"over the pair's 2*judges directed scores is significant at "
                                f"{VS_ORIGINAL_ALPHA}; with so few scores NEITHER rule is "
                                f"well-powered, and every row reports its wins/losses/ties and p",
        "tiebreak_defect_floor": _score_model_floor(ctx, floor),
        "dedup_mode": (dedup_mode_of(ctx) if dedup is None else str(dedup)),
        "tiebreaks": ["ordered per-cell defect census over the canonical "
                      "severity_tier_category prefix up to K = max(kth_defect_cell(A,k), "
                      "kth_defect_cell(B,k)) when both defect totals are >= k, each cell a "
                      "separate lexicographic rung (fatal->critical->major->minor, tier order, "
                      "peer then own), ascending",
                      "full defect_total when the prefix ties or when either version is below k",
                      "-median", "-mean", "IQR", "digest",
                      "the incumbent rule is applied before the comparator and digest on an exact "
                      "(median, mean, IQR) tie"],
        "tiebreak_notes": "median/mean/IQR are PANEL statistics (verifiable); the cumulative "
                          "counts come from the panel's own ledger rows: each cell is the "
                          "count of one (severity, tier, source) combination "
                          "(reports/round<r>_issue_matrix.csv) on the same four severity rungs "
                          "the long-form census reports (fatal, critical, major, minor); the "
                          "v2 comparator compares the ordered cells in the canonical "
                          "severity_tier_category order (reports/round<r>_"
                          "issue_cumulative.csv) up to the pair's kth-defect cell when both "
                          "defect totals are >= k (`tiebreak_defect_floor`, default 10), or "
                          "compares the full defect totals when the prefix ties or either "
                          "version is below k; the median, then the mean, the IQR and the digest "
                          "are the fallbacks below it, so a fatal defect never ties the same "
                          "total of minor ones; "
                          "`dedup_mode` location (the default) merges rows across sheets ONLY on "
                          "the structured key; the opt-in `dedup_mode` off performs NO "
                          "cross-sheet matching (a judge sheet that repeats a row in the same "
                          "sheet counts it once, a row two sheets both filed counts twice). The "
                          "structured key is the same "
                          "defect class -- the NORMALIZED CHECK ID, whatever the sheet cites, "
                          "e.g. M01/M02/J3/FMT-*, never a closed set --, the same exact line "
                          "number, both excerpts >= DEDUP_MIN_WORDS words "
                          "with token-set Jaccard >= DEDUP_FUZZY_THRESHOLD), never merges rows "
                          "without a parseable line or a short excerpt, and records every merge "
                          "in reports/round<r>_dedup_audit.json; vs_base is reported (the incumbent margin a human reads) "
                          "but is deliberately NOT a ranking key: its 2*judges directed scores "
                          "are few enough that one outlier session flips its sign statistic; "
                          "critical_remaining and writing_remaining are SELF-REPORTED by the "
                          "producing agent, reported and cross-checked but NOT ranked; an exact "
                          "tie on median, mean and IQR keeps the incumbent base (the census "
                          "rungs and the digest never dethrone it); the content digest is the "
                          "provenance-free fallback so an arm's NAME never decides a tie; "
                          "manual_steps, caption length and hand-off placeholders are reported, "
                          "never ranked",
        "reported_but_not_ranked": ["manual_steps", "figure-caption length (M18)",
                                    "hand-off placeholders",
                                    "critical_remaining (self-reported)",
                                    "writing_remaining (self-reported)"],
        "visual_tools_detected": visual_tools_summary(),
        "review_contract": "submission_dir must resolve to base/, the coverage table must carry "
                           "every required check id, guided_review/artifacts/ must exist, finding ids "
                           "must be unique, and prior-round findings must be reconciled",
        "base_is_winnable": True,
        "note_on_gates": "caption length and hand-off placeholders are advisory and never gate; "
                         "the eligibility gates are a complete panel for every ranked row, "
                         "the vs-original anti-regression gate for a fresh arm, and for a "
                         "repaired candidate a clean independent verification (unresolved "
                         "rows or blocked verification work withhold a{k}r from the judge "
                         "field)",
    }


def _increment_counter_name(name: str):
    """The user's generation counter: int(field) + 1.

    The counter is normally the second dash-separated word
    ("cnb-11-3-suppAll-i.tex" -> "cnb-12-3-suppAll-i.tex"). A submit-prefixed
    name may put its project label before the counter
    ("submit-cnb-11-..."), so when the SECOND word is not a POSITIVE integer,
    the THIRD word is used instead ("submit-cnb-12-..."). Nothing is renamed
    when neither candidate is a positive integer: a zero value, an empty field
    and a non-numeric label are all left exactly as they are.
    """
    stem = Path(name).stem
    suffix = name[len(stem):]
    parts = stem.split("-")
    index = None
    for candidate in (1, 2):
        if candidate < len(parts) and re.fullmatch(r"0*[1-9]\d*", parts[candidate] or ""):
            index = candidate
            break
    if index is None:
        return None
    try:
        number = int(parts[index])
    except ValueError:
        return None
    parts[index] = str(number + 1)
    return "-".join(parts) + suffix


def _increment_final_clean_counters(dirp: Path) -> dict:
    """Increment the generation counter in every filename under dirp.

    Returns {"renamed": N, "file_map": {old_rel: new_rel}, "collisions": [...]}
    after applying the renames AND repointing the references inside text files
    (LaTeX
    \\input/\\include/\\includegraphics/\\addbibresource/\\bibliography,
    \\graphicspath, build scripts, derived .aux/.bcf/.bbl text), so the
    incremented package stays buildable as the next run's --source.

    Two sources that increment to the SAME name (for example "cnb-011-x" and
    "cnb-11-x", both -> "cnb-12-x") are not renamed at all: the pairs are
    returned under "collisions" and the caller aborts the publication, because
    renaming them would destroy one of them. Ordinary transient occupancy
    ("cnb-11-x" -> "cnb-12-x" while "cnb-12-x" itself is moving to "cnb-13-x")
    is handled by renaming every source to a unique temporary name first and
    then to its final name.

    `raw-data/` is EXCLUDED, in both directions: the
    author's data files keep their names (renaming one inside the read-only tree
    would both fail and silently change an input), and their text is never
    rewritten. References INTO raw-data from the manuscript's own files are
    still repointed, because the callee's file_map carries their relative paths.
    """
    raw_data_skipped = 0
    files = []
    for p in sorted(dirp.rglob("*")):
        if not p.is_file():
            continue
        if is_evidence_rel(p.relative_to(dirp).as_posix()):
            raw_data_skipped += 1
            continue
        files.append(p)
    # The counter runs on the pipeline's OWN copy of the package, so it owns the
    # write bits -- but the copy inherits the source's modes, and the source may
    # be read-only outside raw-data too. Clear them (never inside raw-data).
    make_tree_writable(dirp, skip_top=EVIDENCE_DIRNAMES)
    file_map = {}
    for p in files:
        rel = p.relative_to(dirp).as_posix()
        new_name = _increment_counter_name(p.name)
        parent = posixpath.dirname(rel)
        file_map[rel] = (f"{parent}/{new_name}" if parent else new_name) if new_name else rel
    renamed = {old: new for old, new in file_map.items() if new != old}
    targets = {}
    for old_rel, new_rel in renamed.items():
        targets.setdefault(new_rel, []).append(old_rel)
    collisions = [f"{new} <- {', '.join(sorted(srcs))}"
                  for new, srcs in sorted(targets.items()) if len(srcs) > 1]
    if collisions:
        return {"renamed": 0, "file_map": {}, "collisions": collisions}
    staged = []
    for i, (old_rel, new_rel) in enumerate(sorted(renamed.items())):
        src = dirp / old_rel
        tmp = dirp / f".paper_counter_tmp_{os.getpid()}_{i}"
        while tmp.exists():
            i += 1
            tmp = dirp / f".paper_counter_tmp_{os.getpid()}_{i}"
        src.rename(tmp)
        staged.append((tmp, new_rel))
    for tmp, new_rel in staged:
        tmp.rename(dirp / new_rel)
    if renamed:
        reverse = {new: old for old, new in file_map.items()}
        for new_rel in sorted(file_map.values()):
            if not _view_is_text(new_rel):
                continue
            p = dirp / new_rel
            raw = p.read_bytes()
            text = raw.decode("utf-8", "surrogateescape")
            text = _rewrite_view_references(text, reverse[new_rel], new_rel, file_map)
            _encoded = text.encode("utf-8", "surrogateescape")
            try:
                # Atomic no-follow writer: replaces a planted symlink entry
                # instead of writing through it and cannot leave partial bytes
                # in the judge view (F48).
                write_bytes_atomic(p, _encoded)
            except OSError:
                # A file mode the writer could not clear (an ACL, a Windows lock):
                # the content pass is best-effort, the rename above already
                # happened, and the caller records the counter's own result.
                make_writable(p, directory=False)
                write_bytes_atomic(p, _encoded)
    return {"renamed": len(renamed), "file_map": renamed, "collisions": [],
            "raw_data_untouched": raw_data_skipped}


def decide_certification(gate_problems, rounds_data, chain_ok, panel_gaps, final_regression,
                         provisional, require_complete, final_round, rounds_total,
                         final_clean, clean_reason, auto_promoted=None,
                         named_gaps=None) -> dict:
    """The ONE certification verdict: decision.json, the report and the exit code.

    `certified` is true only when nothing blocks AND the answer is not
    provisional; `exit_code` is 5 for a blocker, 4 for a provisional answer
    under --require-complete, and 0 otherwise. `clean_version` records whether
    THIS invocation published corpus_<root>/ (and why not), so a reader
    can tell a fresh package from one left by an earlier decision.

    `auto_promoted` lists rounds whose champion was chosen without a judge panel
    (`--champion-select revise|integrate`). Such an answer can never be
    certified: it is PROVISIONAL by construction, and the reason is a note (not
    a blocker), because the operator asked for exactly this outcome.
    """
    auto_promoted = [int(r) for r in (auto_promoted or [])]
    gaps = [str(g) for g in (named_gaps or []) if str(g).strip()]
    # An auto-promoted champion is PROVISIONAL by construction: the machine
    # verdict must agree with `certification_label`, not merely add a note
    # (F021).
    provisional = bool(provisional or auto_promoted)
    blockers = list(gate_problems)
    if any(rd.get("mismatch") for rd in rounds_data):
        blockers.extend(str(rd["mismatch"]) for rd in rounds_data if rd.get("mismatch"))
    if not chain_ok:
        blockers.append("the pristine/pinned/evidence integrity no longer matches disk")
    if panel_gaps:
        blockers.append("one or more rounds have an incomplete judge panel")
    if final_regression:
        blockers.append(final_regression)
    notes = []
    if provisional and int(final_round) < int(rounds_total):
        notes.append(f"only round {final_round} of {rounds_total} is complete; the answer is "
                     f"provisional")
    if auto_promoted:
        notes.append(
            f"round(s) {', '.join(str(r) for r in auto_promoted)} were auto-promoted without "
            f"a judge panel (--champion-select); an unjudged winner is PROVISIONAL and is "
            f"never a certified panel result")
    if gaps:
        # Named gaps are operator choices, not blockers -- but the verdict, the
        # report and the status readme must carry them, and no output may call
        # such a round clean (AGENTS.md rule 10).
        notes.append("named gap(s) recorded with this decision: " + "; ".join(gaps))
    status = ("certified" if (not blockers and not provisional)
              else ("provisional" if (provisional and not blockers) else "not_certified"))
    # `integrity` is the 2026-12-13 name for what `certified` used to mean: a
    # verdict on the DECISION, never on the manuscript. `certified` stays as a
    # deprecated alias for one release because the test suites and older
    # consumers read it.
    integrity = ("verified" if status == "certified"
                 else ("provisional" if status == "provisional" else "blocked"))
    _fc = final_clean or {}
    _clean_action = str(_fc.get("action") or "") or None
    # `published` describes THIS invocation. A decide run that finds the copy
    # already on disk (`action == "unchanged"`) neither published nor rebuilt
    # it, so the report must not say it did (F44). A direct caller that passes
    # only `{"files": N}` keeps the historical "published" meaning.
    _clean_published = bool(_fc.get("files")) and _clean_action != "unchanged"
    return {"certified": bool(not blockers and not provisional),
            "integrity": integrity,
            "provisional": bool(provisional),
            "auto_promoted": auto_promoted,
            "blockers": blockers,
            "notes": notes,
            "named_gaps": gaps,
            # What THIS invocation exits with: 5 = a blocker, 4 = a provisional
            # answer under --require-complete, 0 = certified (or a deliberately
            # provisional answer without the flag).
            "exit_code": (5 if blockers
                          else (4 if (provisional and require_complete) else 0)),
            "clean_version": {"published": _clean_published,
                              "action": _clean_action,
                              "status": status,
                              "readme": FINAL_CLEAN_README_NAME,
                              "skipped_reason": clean_reason or None}}


def decision_label(certification) -> str:
    """`VERIFIED` / `PROVISIONAL` / `BLOCKED` for the DECISION axis.

    The verdict says the panel was complete and the champion re-derives from
    the recorded ledger; it is NOT a claim about the manuscript. The word
    `CERTIFIED` was retired (2026-12-13) because it borrows the authority of an
    external attestation for a statement about the decision's integrity.

    `AUTO-PROMOTED — PROVISIONAL (NOT JUDGED)` stays verbatim: rule 5 mandates
    that label for an unjudged winner, whether or not a blocker is recorded.
    """
    cert = certification or {}
    if cert.get("auto_promoted"):
        return "AUTO-PROMOTED — PROVISIONAL (NOT JUDGED)"
    _blockers = cert.get("blockers")
    _has_blockers = (bool(_blockers.strip()) if isinstance(_blockers, str)
                     else bool(_blockers))
    if cert.get("certified"):
        label = "VERIFIED"
    elif cert.get("provisional") and not _has_blockers:
        # A provisional answer WITH a blocker is blocked: `decide_certification`
        # records integrity "blocked" for exactly that state, so the label must
        # agree with it (a report must not say PROVISIONAL and BLOCKED at once).
        label = "PROVISIONAL"
    else:
        label = "BLOCKED"
    if cert.get("guided_review_gap"):
        label += " (guided review off — named gap)"
    return label


def submission_label(certification) -> str:
    """`READY` / `NOT READY` / `NOT ASSESSED` for the SUBMISSION axis."""
    cert = certification or {}
    ready = cert.get("submission_ready")
    if ready is True:
        return "READY"
    if ready is False:
        return "NOT READY"
    return "NOT ASSESSED"


def certification_label(certification) -> str:
    """One-line compatibility rendering for the console, `status` and legacy callers.

    The readme and the decision report print the two axes on their own lines
    (`decision_label` / `submission_label`), so neither word has to carry both
    meanings at once.
    """
    cert = certification or {}
    decision = decision_label(cert)
    if decision.startswith("AUTO-PROMOTED"):
        return decision
    return f"{decision} — SUBMISSION {submission_label(cert)}"


def final_clean_reason(final: dict, rounds_data: list, rounds_total: int, final_regression,
                       chain_ok: bool, provisional: bool, panel_gaps: dict,
                       gate_problems: list, auto_promoted=None, skipped=None,
                       named_gaps=None) -> str:
    """The note the corpus sibling readme carries ("" = none).

    Mirrors decide_certification's blockers: ANY round whose stored champion
    failed recomputation blocks the verdict, not only the final round. The
    inlined form checked `final["mismatch"]` alone, so decision.json could carry
    `corpus.certified: true` beside `certification.certified:
    false` when an earlier round mismatched.
    """
    _gap_suffix = (("; named gap(s): " + "; ".join(str(g) for g in named_gaps))
                   if named_gaps else "")

    def _with_gaps(reason: str) -> str:
        """Append the named gaps to a NON-clean reason.

        A clean verdict stays "" (certified) and carries its gaps in
        `certification.notes`/the status readme; this helper only makes sure a
        NON-certified reason names them too, so the sibling readme cannot omit
        the operator's opt-outs.
        """
        return (reason + _gap_suffix) if reason else reason

    if skipped:
        return _with_gaps(f"the corpus package was not published: {skipped}")
    if any(rd.get("mismatch") for rd in rounds_data):
        return _with_gaps("a stored champion failed recomputation")
    if final_regression:
        return _with_gaps(final_regression)
    if not chain_ok:
        return _with_gaps("the content-addressed chain is broken")
    if auto_promoted:
        return _with_gaps("the champion was auto-promoted without a judge panel "
                          f"(round(s) {', '.join(str(r) for r in auto_promoted)}; "
                          f"--champion-select); it is PROVISIONAL, not a certified panel result")
    # A NAMED gate blocker (the TOLERATED_FAIL note, an incomplete round, a
    # publication problem) is more informative than the generic provisional
    # sentence: a tolerated FINAL round was reported as "only round R of R is
    # complete" and never named the tolerated stage (F102). When BOTH a panel
    # gap and named blockers exist, report both -- the early panel-gap return
    # used to hide the actionable blockers (F011).
    if gate_problems and panel_gaps:
        return _with_gaps("; ".join(list(gate_problems)
                                    + ["the judge panel is incomplete"]))
    if panel_gaps:
        return _with_gaps("the judge panel is incomplete")
    if gate_problems:
        return _with_gaps("; ".join(gate_problems))
    if provisional:
        return _with_gaps(f"only round {final['round']} of {rounds_total} is complete "
                          f"(the champion is provisional)")
    return ""



