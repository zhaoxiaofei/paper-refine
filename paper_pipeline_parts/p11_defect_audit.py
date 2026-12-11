# -*- coding: utf-8 -*-
# Part 11/30 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# ======================================================================================
# LLM defect audit (diagnostic): flag every round<N>_defects.csv row TP or FP and
# write the TP-only report family.  NEVER ranked: the champion selection always
# reads the NON-audited aggregation (see `select_champion`'s callers).
# ======================================================================================
# The panel's defect list is a set of CLAIMS about the packages.  Some are true
# defects (TP), some do not survive inspection (FP -- the quoted text is absent,
# the omission does not exist, the row is attributed to the wrong version, or the
# claim is otherwise unfounded).  The auditor below asks a lightweight LLM
# session to label every defect row; the labels then drive DIAGNOSTIC ONLY files:
#
#   reports/round<r>_auditedTP_defects.csv          the TP rows (+ audit columns)
#   reports/round<r>_auditedTP_issue_census.csv     census re-counted over the TP rows
#   reports/round<r>_auditedTP_issue_matrix.csv     the same matrix over those counts
#   reports/round<r>_auditedTP_issue_cumulative.csv its prefix sums
#   reports/round<r>_auditedTP_raw_scores.csv       the round's score rows (scores are
#                                                   not audited) under the audited name
#   reports/round<r>_auditedTP_dedup_audit.json     merges whose kept row is a TP
#   reports/round<r>_defect_audit.json              the audit's own record (verdicts)
#
# The audited aggregation is a COPY: `agg` itself is never mutated, `sel` never
# reads it, and the champion row/pin is selected from the non-audited agg only.
# An audit that cannot run (no backend) or returns nothing leaves the round
# exactly as it was, minus a warning.
PAPER_DEFECT_AUDIT_ENV = "PAPER_DEFECT_AUDIT_CMD"
DEFECT_AUDIT_LABELS = ("TP", "FP", "UNVERIFIED")
DEFECT_AUDIT_FIELDS = tuple(DEFECT_LIST_FIELDS) + ("audit_label", "audit_reason")


def _defect_audit_prompt(r: int, n_rows: int) -> str:
    return with_context_budget(CONTRADICTION_RULE + F"""You are the pipeline's DEFECT AUDITOR for round {int(r)}.

The round's judge panel filed {int(n_rows)} defect rows. They are in
`defects.json` in this directory: that file is an object whose `defects` array
holds one object per row of `reports/round{int(r)}_defects.csv`, carrying
{{defect_id, version, check, tier, severity, side, target_version, peer_version,
session, judge_index, evidence}}.
`judge_opinions.json` carries the round's resolved directed comparisons (score,
basis, reason and the full resolved[]/introduced[] ledgers) if you need the
surrounding sheet context. `judge_runs.json` maps every judge session id to its
target and its v1..vN label map, so a `vN` in a ledger resolves to a real
version. The delivered corpora the judges saw live under `<root>/runs/<session
id>/` (target/, field/) if your environment can read them.

TASK
For EVERY defect_id in `defects.json`, decide whether the row is a TRUE POSITIVE
or a FALSE POSITIVE about the cited `version`:
  * TP -- the row's claim is supported: the quoted text/number exists where the
    row says it does, or the described difference (missing punctuation, an
    unexpanded acronym, a template-order deviation, a stale code-README
    instruction, a hyphenated page range, a missing figure-legend label, mixed
    terminology, an unqualified p-value, a missing caveat, a wrong numeric
    boundary, an understated availability statement, ...) is real.
  * FP -- the row is contradicted: the cited version contains the text the row
    says is missing, the claimed omission/defect does not exist, the row is
    attributed to the wrong version, or the claim is otherwise unfounded.
  * UNVERIFIED -- the row could not be checked with the material available
    (missing file, unreadable rendering, absent context). It is neither a
    verified true positive nor a false positive; its uncertainty is recorded,
    never promoted to TP.
A style or architecture observation whose quoted text is really there is a TP
(the pipeline counts such rows as minor defects); it is not an FP merely because
you would not have raised it. Never invent evidence. A row you cannot verify is
UNVERIFIED with the reason, not TP.

Write `audit.json` in this directory with EXACTLY this schema (no extra text):
{{
  "verdicts": [
    {{"defect_id": "r{int(r)}-D0001", "label": "TP" | "FP" | "UNVERIFIED",
      "reason": "<<= 40 words: what you checked (a file:line, a verbatim quote or a repeatable computation) and why the label holds>"}}
  ]
}}
Every defect_id from `defects.json` must appear exactly once, with label "TP", "FP" or "UNVERIFIED".
Write only `audit.json`; do not modify any other file.
""")


_DEFECT_AUDIT_LABELS = {
    "tp": "TP", "true_positive": "TP", "true positive": "TP", "true": "TP",
    "pass": "TP", "ok": "TP",
    "fp": "FP", "false_positive": "FP", "false positive": "FP", "false": "FP",
    "fail": "FP",
    "unverified": "UNVERIFIED", "unknown": "UNVERIFIED",
    "uncertain": "UNVERIFIED", "unable": "UNVERIFIED",
}


def _defect_audit_row_label(item):
    """(label or None, reason) for one audit row."""
    if not isinstance(item, dict):
        return None, ""
    raw = item.get("label")
    if raw is None:
        # An EXPLICIT null label must fall back to the recorded verdict alias
        # (`{"label": null, "verdict": "TP"}`); dict.get's default only applies
        # to an absent key, so the valid alias was suppressed (F077).
        raw = item.get("verdict")
    if isinstance(raw, bool):
        label = "TP" if raw else "FP"
    else:
        label = _DEFECT_AUDIT_LABELS.get(" ".join(str(raw or "").split()).lower())
    reason = " ".join(str(item.get("reason") or item.get("basis") or "").split())[:400]
    return label, reason


def _normalize_defect_audit(data, valid_ids) -> dict:
    """{defect_id: (label, reason)} from the auditor's audit.json (junk dropped)."""
    out = {}
    rows = data.get("verdicts") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return out
    for item in rows:
        if not isinstance(item, dict):
            continue
        did = str(item.get("defect_id") or item.get("id") or "").strip()
        if did not in valid_ids or did in out:
            continue
        label, reason = _defect_audit_row_label(item)
        if label is None:
            continue
        out[did] = (label, reason)
    return out


# The audit prompt asks for "what you checked and why the label holds" (<= 40
# words). A one-character token is not that reason; the coverage gate used to
# accept any non-empty string, so `reason: "x"` discharged a row.
_DEFECT_AUDIT_FILLER_RE = re.compile(
    r"(?i)^(?:ok|okay|yes|y|done|checked|clean|good|fine|pass|passed|true|false|"
    r"nil|null|no|none|n/?a|na|tbd|todo|unknown|x)[.!]?$")
# The regex above is anchored to the WHOLE reason, so a repeated filler token
# ("x x x", "ok ok ok", "n/a n/a") slipped past it and only had to carry three
# alphanumeric characters. Match the same vocabulary per word instead.
_DEFECT_AUDIT_FILLER_TOKEN_RE = re.compile(
    r"(?i)^(?:ok|okay|yes|y|done|checked|clean|good|fine|pass|passed|true|false|"
    r"nil|null|no|none|n/?a|na|tbd|todo|unknown|x)[.!]?$")


def _defect_audit_reason_ok(reason) -> bool:
    """Is this audit reason a usable basis rather than a placeholder token?"""
    text = " ".join(str(reason or "").split()).strip(" \t.;:,—-–")
    if not text or _DEFECT_AUDIT_FILLER_RE.match(text):
        return False
    if _reason_is_generic_filler(text):
        return False
    # A basis names what was checked and why the label holds. After the filler
    # words are dropped, one repeated content word is still no basis, so require
    # two distinct content words (F099).
    # A no-work sentence (`not attempted`, `unable to check`, `pending`) names
    # no basis: the TP label would be certified without any work (F06). A named
    # reason that merely mentions the word and cites a location is real (R06).
    if _nowork_token_is_reason(text):
        return False
    words = [w for w in text.split()
             if not _DEFECT_AUDIT_FILLER_TOKEN_RE.match(w)]
    # A one/two-character token ("a", "b", "x") is not content: "a b c" used
    # to pass as a basis because it produced three distinct words.
    content = [w for w in words if re.search(r"[A-Za-z0-9]", w)
               and len(re.sub(r"[^A-Za-z0-9]", "", w)) >= 2]
    # A named locator (a file, `file:line`, a quote, a URL, a value) IS a basis
    # even when it is the only content token: "checked main.md:4" used to be
    # rejected because "checked" is filler and one content word is not two.
    has_evidence = bool(_DEFECT_AUDIT_EVIDENCE_RE.search(text))
    if len({w.lower() for w in content}) < 2 and not has_evidence:
        return False
    # An anonymous pointer ("see above", "as discussed") names no artifact,
    # location or computation; the review-coverage gate already refuses it as
    # F040 filler, so the audit reason gate refuses the same phrase (F132).
    # A bare "see the file" is the same defect.
    if re.fullmatch(
            r"(?i)(?:see\s+(?:the\s+)?(?:above|below|here|there|prior|previous|"
            r"report|details?|file|source|sheet|document|artifact|paper)|"
            r"as\s+(?:discussed|above|before|noted|stated)|ditto|ibid(?:\.|em)?)"
            r"[.!]?", text):
        return False
    return len(re.findall(r"[A-Za-z0-9]", text)) >= 3


# A DROP (an FP label) removes a defect row from the diagnostic TP-only report,
# so its basis must be re-runnable: a file/path with a recognised extension, a
# line/paragraph locator, a verbatim quote, a URL, or a repeatable computation.
# Two content words of prose ("the rule says so") discharged a drop with no
# evidence at all (F020). A bare `word/word` phrase ("the code/analysis path")
# is prose, not a path: the file alternative below already accepts a real
# evidence file (`raw-data/survival.tsv`, `code/analysis.py`), so there is no
# separate directory alternative to satisfy the gate without evidence (F020).
_DEFECT_AUDIT_EVIDENCE_RE = re.compile(
    r"`[^`\n]{3,}`"                                     # `quoted text`
    r"|(?<![\w`])[\"'][^\"'\n]{3,}[\"']"                # "quoted phrase"
    r"|\b[\w./-]+\.(?:md|txt|tex|docx|doc|json|csv|tsv|py|bib|pdf|"
    r"xlsx?|html?|xml|yml|yaml)\b"                      # a file
    r"|\b(?:line|lines|p\.|page|paragraph|para|section|row|col(?:umn)?|"
    r"table|figure)\s*\d+"                              # a locator
    r"|:\d+\b|https?://\S+"                             # file:line / URL
    # A bare statistic ("pressure 1.5", "p<.05", "2.0 vs 3.0") is not
    # re-runnable evidence; a real computation also names the artifact or the
    # check, which the alternatives above already accept (F036).
)


def _defect_audit_drop_reason_ok(reason) -> bool:
    """An FP drop needs the ordinary basis AND re-runnable evidence."""
    return (_defect_audit_reason_ok(reason)
            and bool(_DEFECT_AUDIT_EVIDENCE_RE.search(str(reason or ""))))


def _defect_audit_coverage(data, valid_ids, verdicts) -> dict:
    """What the submitted audit did and did not cover.

    `_normalize_defect_audit` keeps the first duplicate so the caller can show
    what was said, but a duplicate is a CONFLICT, not a vote: the run is not a
    successful audit unless every submitted id has exactly one valid verdict and
    a reason (F-028).
    """
    rows = data.get("verdicts") if isinstance(data, dict) else data
    rows = rows if isinstance(rows, list) else []
    duplicates, invalid, no_reason = set(), set(), set()
    seen = set()
    for item in rows:
        if not isinstance(item, dict):
            continue
        did = str(item.get("defect_id") or item.get("id") or "").strip()
        if did not in valid_ids:
            continue
        if did in seen:
            duplicates.add(did)
            continue
        seen.add(did)
        label, reason = _defect_audit_row_label(item)
        if label is None:
            invalid.add(did)
        elif label == "FP":
            if not _defect_audit_drop_reason_ok(reason):
                no_reason.add(did)
        elif not _defect_audit_reason_ok(reason):
            no_reason.add(did)
    return {"expected": len(valid_ids), "labelled": len(verdicts),
            "missing": sorted(set(valid_ids) - set(verdicts)),
            "duplicate_ids": sorted(duplicates),
            "invalid_labels": sorted(invalid),
            "empty_reasons": sorted(no_reason)}


def _defect_audit_coverage_incomplete(coverage: dict) -> bool:
    """True when the coverage record leaves any row unlabelled or unexplained."""
    return any(coverage.get(k) for k in
               ("missing", "duplicate_ids", "invalid_labels", "empty_reasons"))


def _defect_audit_incomplete_reason(coverage: dict) -> str:
    bits = []
    for key, word in (("missing", "unlabelled"), ("duplicate_ids", "duplicate"),
                      ("invalid_labels", "invalid-label"),
                      ("empty_reasons", "no-reason")):
        if coverage.get(key):
            bits.append(f"{len(coverage[key])} {word}")
    return "the audit is incomplete: " + ", ".join(bits)


def _defect_audit_answer_error(answer: Path) -> str:
    """None for an absent/safe answer; an error string for a link/non-regular file.

    The audit sandbox is agent-writable.  `Path.exists` and `shutil.copyfile`
    FOLLOW a symlink, so an audit.json pointing at a host file used to be copied
    into reports/.../audit.previous.json (F108).  lstat + S_ISREG refuses the
    link itself, before anything opens the target.
    """
    try:
        st = os.lstat(answer)
    except FileNotFoundError:
        return None
    except OSError as e:
        return f"audit.json could not be inspected ({e}); refusing it"
    if not stat.S_ISREG(st.st_mode):
        return "audit.json is not a regular file (a symlink/FIFO is refused)"
    if st.st_nlink != 1:
        return f"audit.json has {st.st_nlink} links (a multiply-linked answer is refused)"
    return None


def _backend_label(cmd) -> str:
    """The argv as an operator reads it, with secret-shaped values redacted."""
    try:
        return " ".join(str(x) for x in redact_argv(cmd)) or "(none)"
    except Exception:                                                # noqa: BLE001
        return " ".join(str(x) for x in (cmd or [])) or "(none)"


def _audit_heartbeat(tag: str, stop: threading.Event, every: int = 300) -> None:
    """One line per `every` seconds while a long audit session runs.

    `_execute_attempt_raw` appends the transcript only after the child returns,
    so a four-hour session leaves the console completely silent: it is
    indistinguishable from a hang.  The heartbeat is the operator's evidence
    that the stage is alive and how long it has been running.
    """
    started = time.time()
    while not stop.wait(every):
        print(f"{tag} still running ({int((time.time() - started) // 60)}m); "
              f"no verdict yet", flush=True)


def run_defect_audit_agent(ctx: Ctx, r: int, payload: dict, cmd: list,
                           timeout: int = None) -> tuple:
    """Run the LLM defect audit; returns ({defect_id: (label, reason)}, info).

    Mirrors `run_judge_conflict_agent`: the session is a small, self-contained
    sandbox next to the round's reports, its answer is schema-checked, and any
    failure is recorded in `info` (never raised into the round).
    """
    sb = ctx.reports_dir / F"defect_audit_round{int(r)}"
    sb.mkdir(parents=True, exist_ok=True)
    write_json_atomic(sb / "defects.json",
                      {k: v for k, v in payload.items() if k != "judge_runs"})
    write_json_atomic(sb / "judge_runs.json", payload.get("judge_runs") or {})
    # The sheets' own ledgers are context for the auditor; best effort only --
    # the audit's required input is defects.json.
    try:
        opinions = round_judge_opinions(ctx, int(r), field=payload.get("field"))
    except Exception:                                            # noqa: BLE001
        opinions = []
    write_json_atomic(sb / "judge_opinions.json",
                      {"run": payload.get("run"), "round": int(r),
                       "generated": utcnow(), "opinions": opinions})
    write_text_atomic(sb / "PROMPT.md",
                      _defect_audit_prompt(r, len(payload.get("defects") or [])))
    answer = sb / "audit.json"
    # Honour the operator's timeout: the old `max(60, ...)` silently raised a
    # 10-30 s smoke timeout to 60 s (and a >1 h one was silently cut), so the
    # recorded attempt did not reflect the requested limit. 0 means "no
    # timeout" exactly as it does on the run path; only a missing value takes
    # the documented default.
    seconds = int(timeout) if timeout is not None else 1800

    def _refuse(error: str) -> tuple:
        return {}, {"used": True, "command": [str(x) for x in cmd], "rc": None,
                    "error": error, "duration": 0.0,
                    "timeout_requested": timeout, "timeout": seconds,
                    "sandbox": str(sb), "ok": False}

    answer_error = _defect_audit_answer_error(answer)
    if answer_error:
        return _refuse(answer_error)
    if answer.exists():
        try:
            # Keep the PREVIOUS submission before this attempt replaces it: a
            # partial/failed audit is still evidence of what the agent checked,
            # and the failure path records its coverage (F169). Read through a
            # no-follow descriptor so a planted link cannot exfiltrate its target.
            previous = read_regular_file(answer, MAX_JSON_BYTES)
            write_bytes_atomic(sb / "audit.previous.json", previous)
        except OSError:
            pass
        # The unlink is the CREATION BARRIER: the old answer must be gone before
        # the agent runs, or an agent that writes nothing leaves the previous
        # run's verdicts to be read as this attempt's answer (F102).
        try:
            answer.unlink()
        except OSError as e:
            return _refuse(
                f"the previous audit.json could not be removed ({e}); refusing "
                f"to read it as this attempt's answer")
        if answer.exists():
            return _refuse(
                "the previous audit.json still exists after removal; refusing "
                "to read it as this attempt's answer")
    # A CLI that is installed but cannot authenticate (a logged-out codex) does
    # not fail: it blocks for the whole stage budget while it retries.  Probe it
    # BEFORE the budget is committed, so a broken backend costs a second, not
    # four hours (2026-12-11: two roots each lost their full 14400 s this way).
    backend_problem = _agent_backend_problem(cmd)
    if backend_problem:
        print(f"[defect-audit] WARNING: round {int(r)}: {backend_problem}; the audit "
              f"is skipped instead of spending its {seconds}s stage budget",
              flush=True)
        return _refuse(f"{backend_problem}; the session was not launched")
    rec = {"id": F"defect_audit_round{int(r)}", "kind": "defect_audit",
           "attempts_done": 0}
    # A long audit is a silent audit: the verdict is only readable when the
    # session ends, so say what is running, on which backend, and for how long,
    # then keep saying it is alive.  A stage that prints nothing for hours used
    # to be indistinguishable from a hang (2026-12-11).
    n_rows = len(payload.get("defects") or [])
    print(f"[defect-audit] round {int(r)}: {n_rows} defect row(s) -> "
          f"{_backend_label(cmd)} (timeout {seconds}s); the verdict is written when "
          f"the session ends", flush=True)
    stop = threading.Event()
    threading.Thread(target=_audit_heartbeat,
                     args=(f"[defect-audit] round {int(r)}:", stop),
                     daemon=True, name="defect-audit-heartbeat").start()
    try:
        res = _execute_attempt_in(sb, rec, [str(x) for x in cmd], seconds,
                                  prompt_name="PROMPT.md", log_name="_agent.log",
                                  archive_marker=False)
    finally:
        stop.set()
    info = {"used": True, "command": [str(x) for x in cmd], "rc": res.get("rc"),
            "error": res.get("error"), "duration": round(float(res.get("dur") or 0.0), 1),
            "timeout_requested": timeout, "timeout": seconds,
            "sandbox": str(sb)}
    answer_error = _defect_audit_answer_error(answer)
    if answer_error:
        info["error"] = answer_error
        info["ok"] = False
        return {}, info
    data = read_json(answer, revive=False, lenient=True)
    if not isinstance(data, (dict, list)):
        info["error"] = info.get("error") or "the agent wrote no parseable audit.json"
        info["ok"] = False
        return {}, info
    valid = {str(x.get("defect_id")) for x in (payload.get("defects") or [])
             if isinstance(x, dict)}
    verdicts = _normalize_defect_audit(data, valid)
    coverage = _defect_audit_coverage(data, valid, verdicts)
    info["verdicts"] = len(verdicts)
    info["coverage"] = coverage
    incomplete = _defect_audit_coverage_incomplete(coverage)
    info["partial"] = bool(verdicts) and incomplete
    info["ok"] = bool(verdicts) and not incomplete
    if not verdicts:
        info["error"] = info.get("error") or "the agent labelled no defect row"
    elif incomplete:
        info["error"] = (info.get("error")
                         or _defect_audit_incomplete_reason(coverage))
    return verdicts, info


#: Sources that are an OPERATOR's explicit choice: such a backend survives into
#: a later `decide` through state.json.  An AUTOMATIC resolution is re-derived on
#: every command, so repairing the default (or changing the run's agent) takes
#: effect at the next invocation instead of being frozen by the first one.
DEFECT_AUDIT_EXPLICIT_SOURCES = ("defect-audit-cmd", "defect-audit",
                                 "defect-audit-env")


def default_defect_audit_cmd(judge_cmd=None):
    """The default backend for the defect audit (None when unusable).

    The audit runs on the JUDGE PANEL's backend by default: the same harness and
    model as every other session in the run.  A separate `codex-lite` default
    made an audit that is ON by default depend on a SECOND CLI being installed
    and logged in; on 2026-12-11 a logged-out codex spent the full 4 h stage
    budget on an authentication retry (twice, on two roots) and the round could
    only finish after its timeout.  PAPER_DEFECT_AUDIT_CMD still wins; the
    lightweight `codex-lite` preset and PAPER_AGENT_CMD survive only as a LAST
    RESORT for the case where the judge argv cannot be reused at all (a judge
    that is not a shipped agent CLI leaves the audit OFF instead -- see
    `resolve_defect_audit_cmd`).
    """
    cmd = _conflict_agent_cmd_from_env(PAPER_DEFECT_AUDIT_ENV)
    if cmd:
        return cmd if _conflict_cmd_usable(cmd) else None
    same = same_backend_cmd(judge_cmd)
    if same:
        return same
    try:
        cmd = resolve_agent_cmd("codex-lite", None, use_env=False)
    except SystemExit:
        cmd = None
    if cmd and _conflict_cmd_usable(cmd):
        return cmd
    cmd = _conflict_agent_cmd_from_env("PAPER_AGENT_CMD")
    return cmd if (cmd and _conflict_cmd_usable(cmd)) else None


def resolve_defect_audit_cmd(args, judge_cmd, judge_manual: bool,
                             recorded: dict = None) -> tuple:
    """(cmd, source) for ONE round's LLM defect audit (None = skip).

    The audit is ON by default and, by default, on the run's OWN backend: the
    judge panel's harness and model (see `same_backend_cmd`), so every agent
    session in one run is one configuration.  An explicit --defect-audit[-cmd] /
    PAPER_DEFECT_AUDIT_CMD wins and is remembered across commands; a manual
    judge wave and a custom/stub judge backend stay off unless the operator asks
    for the audit explicitly.  A recorded backend is DIAGNOSTIC: it never turns
    the audit back on for a backend that must not run it, and an AUTOMATIC one is
    re-derived rather than reused, so it cannot pin a broken default forever.

    An unusable-but-installed CLI (a logged-out codex) is refused when the
    session is launched, not here: resolution stays a pure function of the
    arguments and the recorded state.
    """
    if getattr(args, "no_defect_audit", False):
        return None, "disabled"
    explicit = getattr(args, "defect_audit_cmd", None)
    agent = getattr(args, "defect_audit", None)
    if explicit:
        try:
            return resolve_agent_cmd(agent or "codex-lite", explicit), "defect-audit-cmd"
        except SystemExit:
            print("[defect-audit] WARNING: --defect-audit-cmd could not be resolved; "
                  "skipping the LLM defect audit")
            return None, "unresolved"
    if agent == "manual":
        return None, "manual"
    if agent:
        try:
            return resolve_agent_cmd(agent, None, use_env=False), "defect-audit"
        except SystemExit:
            return None, "unresolved"
    env_cmd = _conflict_agent_cmd_from_env(PAPER_DEFECT_AUDIT_ENV)
    if env_cmd:
        if _conflict_cmd_usable(env_cmd):
            return env_cmd, "defect-audit-env"
        return None, "unusable-env"
    recorded = recorded or {}
    recorded_cmd = recorded.get("cmd")
    recorded_source = str(recorded.get("source") or "")
    # A recorded EXPLICIT choice is the operator asking for the audit: it
    # outranks the judge-shape heuristics, so a `--defect-audit-cmd` chosen on
    # `run` is not silently lost on a later `decide` just because the judge is
    # manual or a custom/stub backend. A recorded opt-out still wins.
    if recorded_source == "disabled":
        return None, "disabled"        # a previous --no-defect-audit stays off
    if recorded_source == "manual":
        return None, "manual"
    if recorded_source in DEFECT_AUDIT_EXPLICIT_SOURCES \
            and isinstance(recorded_cmd, list) and recorded_cmd:
        return [str(x) for x in recorded_cmd], "recorded"
    if judge_manual:
        return None, "manual"
    if judge_cmd is None:
        # The judge argv was not replayable (a legacy/redacted root): refuse
        # rather than launching a lone binary as if it were a full backend.
        return None, "unavailable"
    if not _looks_like_preset_cmd(judge_cmd):
        # A custom/stub judge backend is usually a test harness or a foreign CLI:
        # do not spawn a second protocol on it unless the operator opts in.
        return None, "custom-backend"
    # ... and everything else is the run's own backend, at the same harness and
    # model, unless the judge is not a shipped agent CLI.
    same = same_backend_cmd(judge_cmd)
    if same:
        return same, "same-as-judge"
    light = default_defect_audit_cmd(judge_cmd)
    if light is not None:
        return light, "lightweight-default"
    return None, "unavailable"


def defect_audit_record(cmd, source, previous: dict = None) -> dict:
    """The state record for one resolved defect-audit backend.

    `resolve_defect_audit_cmd` reports the DIAGNOSTIC label "recorded" when it
    reuses a backend read from state.  Persisting that label would erase the
    operator's explicit source: the next command would treat an explicit choice
    as automatic, re-derive it from the judge and silently drop it.  Keep the
    source that made the record explicit instead (an explicit recorded choice
    always has one).
    """
    source = str(source or "")
    if source == "recorded":
        previous = previous or {}
        previous_source = str(previous.get("source") or "")
        if previous_source in DEFECT_AUDIT_EXPLICIT_SOURCES:
            source = previous_source
    return {
        "cmd": ([str(x) for x in cmd] if cmd else None),
        "source": source,
        "recorded": utcnow(),
    }


def record_defect_audit_choice(ctx, cmd, source) -> dict:
    """Persist the resolved defect-audit backend on this run's state.

    `run` and `decide` must record the SAME shape: an explicit choice made on
    either command is "remembered across run/decide", and a later invocation
    reads it back instead of re-deriving a different backend.
    """
    record = defect_audit_record(cmd, source,
                                 ctx.state.get("defect_audit") or {})
    ctx.state["defect_audit"] = record
    ctx.save_state()
    return record


def apply_defect_audit(rows: list, verdicts: dict) -> list:
    """The defect rows + `audit_label`/`audit_reason` (unlabelled rows stay None)."""
    out = []
    for row in rows or []:
        item = dict(row)
        label, reason = (verdicts or {}).get(str(row.get("defect_id")), (None, ""))
        item["audit_label"] = label
        item["audit_reason"] = reason
        out.append(item)
    return out


def census_from_filtered_rows(template: dict, rows: list, order_rows: list = None) -> dict:
    """The census shape re-counted over a SUBSET of one round's defect rows.

    `template` is the non-audited `agg["issue_census"]`; its session and
    opportunity denominators are kept (the panel did not change), while every
    count is recomputed from `rows` with the SAME per-(session, version) key
    `build_issue_census` uses.  Rows marked `counted == "no"` (the opt-in
    location-dedup merges) stay excluded, exactly as in the original census.

    `order_rows` is the round's pre-sort `issue_rows` list: the caller's `rows`
    normally arrive in the DEFECT-LIST order (version, severity, tier, session),
    which is not the order `build_issue_census` clustered in. Greedy fuzzy
    matching is not transitive, so re-clustering the sorted list could split a
    cluster the recorded census merged (F165); walking the original order
    instead reproduces the recorded clusters.
    """
    rows = [row for row in (rows or []) if isinstance(row, dict)]

    def _identity(row) -> tuple:
        """The row's cluster-relevant fields (stable across list copies)."""
        return tuple(str(row.get(k) or "") for k in
                     ("version", "source", "session", "tier", "severity",
                      "check", "evidence", "counted"))

    if order_rows:
        positions = {}
        for i, row in enumerate(order_rows):
            if isinstance(row, dict):
                positions.setdefault(_identity(row), []).append(i)

        def _original_order(row):
            seq = positions.get(_identity(row))
            return seq.pop(0) if seq else len(positions) + 1

        rows = sorted(rows, key=_original_order)
    # A location-dedup cluster's representative can be judged FP and removed
    # from the TP-only list while its merged TP duplicate stays -- with
    # `counted=no` and no counted member left. Re-cluster the FILTERED rows
    # instead of trusting the pre-audit flag, so the verified defect is counted
    # once (F-056).
    location_mode = any(str(r.get("dedup_mode") or "") == "location" for r in rows)
    # The rows BEFORE the re-cluster are the ones the sheets really filed: the
    # *_raw counts are taken from them, and the rows the re-cluster merges away
    # are the *_merged counts (F172).
    eligible_rows = rows
    if location_mode:
        accepted, regrouped = {}, []
        for row in rows:
            if str(row.get("dedup_mode") or "") != "location":
                regrouped.append(row)
                continue
            vid = str(row.get("version"))
            sev = str(row.get("severity"))
            cls = dedup_class_id(row.get("check"))
            loc = dedup_location_of(row.get("evidence"))
            src = "own" if str(row.get("source")) == "own" else "peer"
            entries = accepted.setdefault((vid, src), [])
            for kc, kl, _ks, ksev in entries:
                if dedup_rows_match(cls, loc, kc, kl, sev, ksev):
                    break
            else:
                entries.append((cls, loc, row.get("session"), sev))
                regrouped.append(row)
        rows = regrouped

    def _counts(seq):
        counts, seen = {}, set()
        for row in seq:
            if (not location_mode
                    and str(row.get("counted") or "yes").strip().lower() == "no"):
                continue
            vid = str(row.get("version"))
            tier, sev = str(row.get("tier")), str(row.get("severity"))
            if tier not in BASIS_TIERS or sev not in SEVERITIES:
                continue
            key = (str(row.get("session")), vid,
                   _issue_row_key(tier, sev, row.get("evidence"), row.get("check")))
            if key in seen:
                continue
            seen.add(key)
            src = "own" if str(row.get("source")) == "own" else "peer"
            bucket = counts.setdefault((vid, tier, sev), {"own": 0, "peer": 0})
            bucket[src] += 1
        return counts

    counts = _counts(rows)
    raw_counts = _counts(eligible_rows)
    census = {}
    for vid, tpl in (template or {}).items():
        if not isinstance(tpl, dict):
            census[str(vid)] = tpl
            continue
        vid = str(vid)
        n_sessions = tpl.get("sessions_expected")
        sev_totals = {s: {"own": 0, "peer": 0, "total": 0, "raw_own": 0,
                          "raw_peer": 0, "merged_own": 0, "merged_peer": 0}
                      for s in SEVERITIES}
        tiers, own_total, peer_total = {}, 0, 0
        raw_own_total = raw_peer_total = merged_own_total = merged_peer_total = 0
        for tier in BASIS_TIERS:
            per_sev, t_own, t_peer = {}, 0, 0
            for sev in SEVERITIES:
                bucket = counts.get((vid, tier, sev)) or {"own": 0, "peer": 0}
                own, peer = int(bucket.get("own") or 0), int(bucket.get("peer") or 0)
                raw = raw_counts.get((vid, tier, sev)) or {"own": 0, "peer": 0}
                raw_own, raw_peer = int(raw.get("own") or 0), int(raw.get("peer") or 0)
                merged_own = max(0, raw_own - own)
                merged_peer = max(0, raw_peer - peer)
                n_own_opps = int(tpl.get("own_opps") or 0)
                n_peer_opps = int(tpl.get("peer_opps") or 0)
                per_sev[sev] = {
                    "own": own, "peer": peer, "total": own + peer,
                    "raw_own": raw_own, "raw_peer": raw_peer,
                    "merged_own": merged_own, "merged_peer": merged_peer,
                    "peer_rate": (round(peer / n_peer_opps, 6) if n_peer_opps else 0.0),
                    "own_rate": (round(own / n_own_opps, 6) if n_own_opps else 0.0),
                }
                sev_totals[sev]["own"] += own
                sev_totals[sev]["peer"] += peer
                sev_totals[sev]["raw_own"] += raw_own
                sev_totals[sev]["raw_peer"] += raw_peer
                sev_totals[sev]["merged_own"] += merged_own
                sev_totals[sev]["merged_peer"] += merged_peer
                sev_totals[sev]["total"] += own + peer
                raw_own_total += raw_own
                raw_peer_total += raw_peer
                merged_own_total += merged_own
                merged_peer_total += merged_peer
                t_own += own
                t_peer += peer
            for per_sev_row in per_sev.values():
                per_sev_row["per_session"] = (
                    round(per_sev_row["total"] / n_sessions, 4) if n_sessions else None)
            tier_total = t_own + t_peer
            tiers[tier] = {"own": t_own, "peer": t_peer, "total": tier_total,
                           "severities": per_sev,
                           "per_session": (round(tier_total / n_sessions, 4)
                                           if n_sessions else None)}
            own_total += t_own
            peer_total += t_peer
        total = own_total + peer_total
        raw_total = raw_own_total + raw_peer_total
        rate = (round(total / n_sessions, 4) if n_sessions else None)
        census[vid] = dict(tpl, **{
            "tiers": tiers,
            "severities": {s: dict(v, per_session=(round(v["total"] / n_sessions, 4)
                                                   if n_sessions else None))
                           for s, v in sev_totals.items()},
            "own": own_total, "peer": peer_total, "total": total,
            "raw_own": raw_own_total, "raw_peer": raw_peer_total,
            "raw_total": raw_total,
            "merged_own": merged_own_total, "merged_peer": merged_peer_total,
            "merged": merged_own_total + merged_peer_total,
            "dedup_audit": [],
            "per_session": rate,
            "raw_per_session": (round(raw_total / n_sessions, 4)
                                if n_sessions else None)})
    return census


def audited_defect_agg(ctx: Ctx, r: int, agg: dict, labelled: list) -> dict:
    """A COPY of `agg` whose defect list/census hold only the auditor's TP rows.

    The score rows, stats, field and every other key are shared with the original
    aggregation: scores are not audited, so the medians/means the table prints are
    the recorded ones.  This dict is used ONLY for the diagnostic files and the
    second member table -- never for `select_champion`/`pin_champion`.
    """
    rows = [{k: v for k, v in x.items() if k not in ("audit_label", "audit_reason")}
            for x in (labelled or []) if x.get("audit_label") == "TP"]
    out = dict(agg or {})
    out["issue_rows"] = rows
    out["issue_census"] = census_from_filtered_rows(
        (agg or {}).get("issue_census") or {}, rows,
        order_rows=(agg or {}).get("issue_rows") or [])
    return out


def audited_table_sel(sel: dict) -> dict:
    """`sel` with its DEFECT-derived ranking fields stripped.

    The audited member table must show `defects@K` and the severity totals of the
    TP-only census, but `round_member_table_rows` prefers the ranking row's own
    `issues`/`defect_prefix_total` (the NON-audited numbers `select_champion`
    wrote).  This copy keeps the champion, the tie-break cell count and the
    writing/hand-off metadata while removing exactly those two defect fields, so
    the table re-reads them from the audited aggregation; the score columns and
    the champion note are untouched.
    """
    out = dict(sel or {})
    out["ranking"] = [{k: v for k, v in row.items()
                       if k not in ("issues", "defect_prefix_total")}
                      if isinstance(row, dict) else row
                      for row in (sel or {}).get("ranking") or []]
    return out


def write_round_audited_defects(ctx: Ctx, r: int, labelled: list,
                                name: str = None) -> Path:
    """`reports/round<r>_auditedTP_defects.csv`: the TP rows + audit columns."""
    rows = []
    for item in labelled or []:
        if item.get("audit_label") != "TP":
            continue
        row = {k: item.get(k) for k in DEFECT_LIST_FIELDS}
        row["defect_id"] = item.get("defect_id")
        row["audit_label"] = item.get("audit_label")
        row["audit_reason"] = item.get("audit_reason")
        rows.append(row)
    p = ctx.reports_dir / (name or f"round{r}_auditedTP_defects.csv")
    return write_csv_atomic(p, DEFECT_AUDIT_FIELDS, rows)


def _audited_dedup_payload(ctx: Ctx, r: int, agg: dict, labelled: list) -> dict:
    """The dedup merges whose KEPT row survived the audit as a TP."""
    base = dedup_audit_payload(ctx, r, agg)
    kept = {}
    for item in labelled or []:
        if item.get("audit_label") != "TP":
            continue
        if str(item.get("counted") or "yes").strip().lower() == "no":
            continue
        vid = str(item.get("version"))
        # The merge records store the KEPT excerpt through the location
        # tokenizer (`line 42: quote` -> `line 42 quote`), so this side must be
        # normalized the same way or the `line N: <quote>` form never matches.
        excerpt = " ".join(dedup_location_of(item.get("evidence"))[1])[:200]
        kept.setdefault((vid, str(item.get("session"))), []).append(excerpt)
    merges = []
    for m in base.get("merges") or []:
        key = (str(m.get("version")), str(m.get("kept_session")))
        needle = " ".join(str(m.get("kept_excerpt") or "").split())[:200].lower()
        for excerpt in kept.get(key, []):
            if excerpt[:120] and (excerpt.startswith(needle[:120])
                                  or needle[:120].startswith(excerpt[:120])):
                merges.append(m)
                break
    out = dict(base)
    out["audited"] = True
    out["merged_rows"] = len(merges)
    out["merges"] = merges
    return out


def write_defect_audit_reports(ctx: Ctx, r: int, agg: dict, labelled: list,
                               audited: dict = None) -> list:
    """Write the whole TP-only report family; returns the paths written."""
    audited = audited if audited is not None else audited_defect_agg(ctx, r, agg, labelled)
    out = [
        write_round_audited_defects(ctx, r, labelled),
        write_round_issue_census(ctx, r, audited,
                                 name=f"round{int(r)}_auditedTP_issue_census.csv"),
        write_round_issue_matrix(ctx, r, audited,
                                 name=f"round{int(r)}_auditedTP_issue_matrix.csv"),
        write_round_issue_cumulative(ctx, r, audited,
                                     name=f"round{int(r)}_auditedTP_issue_cumulative.csv"),
        write_round_raw_scores(ctx, r, audited,
                               name=f"round{int(r)}_auditedTP_raw_scores.csv"),
    ]
    p = ctx.reports_dir / f"round{int(r)}_auditedTP_dedup_audit.json"
    write_json_atomic(p, _audited_dedup_payload(ctx, r, agg, labelled))
    out.append(p)
    return out


_AUDITED_DEFECT_REPORT_SUFFIXES = (
    "defects.csv", "issue_census.csv", "issue_matrix.csv",
    "issue_cumulative.csv", "raw_scores.csv", "dedup_audit.json",
)


def _remove_audited_defect_reports(ctx: Ctx, r: int) -> list:
    """Delete this round's TP-only family so a FAILED audit cannot leave a stale
    successful-looking record behind (F101).

    The family is diagnostic only and is rewritten from scratch by the next
    successful audit, so removing it loses no judged data.
    """
    removed = []
    for suffix in _AUDITED_DEFECT_REPORT_SUFFIXES:
        p = ctx.reports_dir / f"round{int(r)}_auditedTP_{suffix}"
        try:
            if p.is_symlink() or p.exists():
                p.unlink()
                removed.append(str(p))
        except OSError as e:                                     # noqa: BLE001
            print(f"[defect-audit] WARNING: could not remove the stale audited "
                  f"report {p}: {e}")
    return removed


def write_round_defect_audit(ctx: Ctx, r: int, agg: dict = None,
                             agent_cmd: list = None, timeout: int = None,
                             force: bool = False, use_agent: bool = True,
                             source: str = "") -> dict:
    """Audit one round's defect list and write the TP-only diagnostic family.

    Idempotent: a stored audit with the same input fingerprint is reused (the
    `run` audit is not paid for twice by a later `decide`).  The audit is
    diagnostic -- it never changes `agg`, `sel`, a pin or a champion.
    """
    r = int(r)
    if agg is None:
        rec = ctx.round_rec(r)
        field = [str(v) for v in (rec.get("field") or [])]
        # The audit re-derives the same defect list as the census, so a legacy
        # round uses the documented historical default "off" rather than
        # today's live config (F035).
        agg = (aggregate_round(ctx, r, field,
                               dedup=rec.get("dedup_mode") or "off")
               if field else {"issue_rows": [], "field": []})
    rows = defect_list_rows(ctx, r, agg)
    # An explicit disable (--no-defect-audit / agent_cmd None) wins over a stored
    # audit: the operator asked for no audit in THIS invocation. It must also
    # win over the empty-rows early return -- R02: otherwise a round with no
    # defect rows leaves a previous SUCCESS's TP-only family on disk, which
    # looks like this invocation's result while the record says audit off.
    if not use_agent or agent_cmd is None:
        # An OFF audit must not leave a previous SUCCESS's TP-only family on
        # disk: the stale files look like this invocation's result while the
        # record says the audit was disabled (F020). Remove them and record the
        # disabled state, exactly as the failed path does. The diagnostic
        # surface lives on `ctx.reports_dir`; a duck-typed context that carries
        # no report area (aggregation-only callers/tests) has no stale family
        # and nowhere to record one, so it still gets the disabled result.
        # An EXPLICIT opt-out (disabled/manual/custom) and an unavailable backend
        # both arrive here as `agent_cmd is None`; they are different outcomes
        # and must not be recorded as "the audit is off".
        resolved = str(source or "").strip().lower()
        if not resolved:
            stored = getattr(ctx, "state", None)
            if isinstance(stored, dict) and isinstance(stored.get("defect_audit"), dict):
                resolved = str(stored["defect_audit"].get("source") or "").strip().lower()
        unavailable = (bool(use_agent) and resolved in
                       ("unavailable", "unusable-env", "unresolved"))
        audit_state = "unavailable" if unavailable else "off"
        reason = (f"the LLM defect audit could not run: no usable agent backend "
                  f"({resolved})" if unavailable else "the LLM defect audit is off")
        removed = []
        reports_dir = getattr(ctx, "reports_dir", None)
        if reports_dir is not None:
            removed = _remove_audited_defect_reports(ctx, r)
            meta_path = reports_dir / f"round{int(r)}_defect_audit.json"
            try:
                write_json_atomic(meta_path, {
                    "run": ctx.root.name, "round": r, "generated": utcnow(),
                    "ok": False, "used": False, "audit": audit_state,
                    "source": resolved or None,
                    "reason": reason, "rows": len(rows)})
            except OSError as e:                                 # noqa: BLE001
                print(f"[defect-audit] WARNING: could not record the disabled audit at "
                      f"{meta_path}: {e}")
        return {"used": False, "skipped": unavailable, "reason": reason,
                "rows": len(rows), "removed": removed}
    if not rows:
        # An ON audit with no rows must clear a previous SUCCESS's TP-only
        # family and record why this invocation produced none: returning here
        # before the removal left stale `round<r>_auditedTP_*` files and an old
        # `ok: true` meta on disk, exactly the failure the disabled path
        # already guards (F068).
        removed = []
        reports_dir = getattr(ctx, "reports_dir", None)
        if reports_dir is not None:
            removed = _remove_audited_defect_reports(ctx, r)
            meta_path = reports_dir / f"round{int(r)}_defect_audit.json"
            try:
                write_json_atomic(meta_path, {
                    "run": ctx.root.name, "round": r, "generated": utcnow(),
                    "ok": False, "used": False,
                    "reason": "no defect rows to audit", "rows": 0})
            except OSError as e:                                 # noqa: BLE001
                print(f"[defect-audit] WARNING: could not record the empty audit at "
                      f"{meta_path}: {e}")
        return {"used": False, "reason": "no defect rows to audit", "rows": 0,
                "removed": removed}
    judge_runs = {}
    for rec in ctx.runs(kind="judge", round_no=r):
        judge_runs[str(rec.get("id"))] = {
            "judge_index": rec.get("judge_index"),
            "target": rec.get("target_id"),
            "label_map": rec.get("label_map") or {},
            "sandbox": rec.get("sandbox"),
        }
    # The fingerprint binds the audit to its INPUT and to the auditor that
    # judged it: the rows alone let a changed backend or prompt reuse verdicts
    # the old one produced (F-050). Judge sessions are part of the evidence the
    # auditor adjudicates against, so their identity is included too.
    audit_identity = {
        "cmd": [str(x) for x in (agent_cmd or [])],
        "prompt": hashlib.sha256(
            _defect_audit_prompt(r, len(rows)).encode("utf-8")).hexdigest(),
        "judge_runs": _json_safe(judge_runs),
    }
    fingerprint = hashlib.sha256(
        json.dumps({"rows": _json_safe(rows), "identity": audit_identity},
                   sort_keys=True, ensure_ascii=False)
        .encode("utf-8")).hexdigest()[:16]
    meta_path = ctx.reports_dir / f"round{int(r)}_defect_audit.json"
    existing = read_json(meta_path, revive=False, lenient=True)
    valid_ids = {str(x.get("defect_id")) for x in rows if isinstance(x, dict)}
    if isinstance(existing, dict) and not force \
            and existing.get("input_fingerprint") == fingerprint \
            and existing.get("ok"):
        verdicts = {}
        for v in existing.get("verdicts") or []:
            if not isinstance(v, dict) or not v.get("defect_id"):
                continue
            label = str(v.get("label") or "").strip().upper()
            if label not in DEFECT_AUDIT_LABELS:
                continue            # a label-less stored row stays UNLABELLED: it is
                # never silently promoted to TP (the writer only stores labelled
                # rows, so this is the hand-edited/stale-metadata path).
            verdicts[str(v["defect_id"])] = (label, str(v.get("reason") or ""))
        labelled = apply_defect_audit(rows, verdicts)
        # `ok: true` alone is not proof: a hand-edited/stale record can still be
        # missing a label or a usable reason. Recompute the SAME coverage the
        # live path uses, and never rebuild the TP-only family from an incomplete
        # stored audit (F100).
        coverage = _defect_audit_coverage(
            {"verdicts": existing.get("verdicts") or []}, valid_ids, verdicts)
        if _defect_audit_coverage_incomplete(coverage):
            _remove_audited_defect_reports(ctx, r)
            reason = _defect_audit_incomplete_reason(coverage)
            try:
                write_json_atomic(meta_path, {
                    "run": ctx.root.name, "round": r, "generated": utcnow(),
                    "input_fingerprint": fingerprint, "ok": False,
                    "partial": bool(verdicts), "rows": len(rows),
                    "tp": sum(1 for x in labelled if x["audit_label"] == "TP"),
                    "fp": sum(1 for x in labelled if x["audit_label"] == "FP"),
                    "unverified": sum(1 for x in labelled
                                      if x["audit_label"] == "UNVERIFIED"),
                    "incomplete": sum(1 for x in labelled if not x["audit_label"]),
                    "agent": existing.get("agent") or {},
                    "coverage": coverage, "reason": reason,
                    "verdicts": [{"defect_id": x["defect_id"],
                                  "label": x["audit_label"],
                                  "reason": x["audit_reason"]}
                                 for x in labelled if x["audit_label"]]})
            except OSError as e:                                 # noqa: BLE001
                print(f"[defect-audit] WARNING: could not record the incomplete "
                      f"stored audit at {meta_path}: {e}")
            return {"used": True, "reused": True, "ok": False,
                    "partial": bool(verdicts), "rows": len(rows),
                    "tp": sum(1 for x in labelled if x["audit_label"] == "TP"),
                    "fp": sum(1 for x in labelled if x["audit_label"] == "FP"),
                    "unverified": sum(1 for x in labelled
                                      if x["audit_label"] == "UNVERIFIED"),
                    "incomplete": sum(1 for x in labelled if not x["audit_label"]),
                    "labelled": labelled,
                    "agent": existing.get("agent") or {},
                    "coverage": coverage, "reason": reason}
        audited = audited_defect_agg(ctx, r, agg, labelled)
        # Self-healing reuse: rewrite the (deterministic) TP-only family from the
        # stored verdicts, so a deleted/partial audited file is restored without
        # paying for another LLM session.
        files = write_defect_audit_reports(ctx, r, agg, labelled, audited=audited)
        return {"used": True, "reused": True, "ok": True, "rows": len(rows),
                "tp": sum(1 for x in labelled if x["audit_label"] == "TP"),
                "fp": sum(1 for x in labelled if x["audit_label"] == "FP"),
                "unverified": sum(1 for x in labelled
                                  if x["audit_label"] == "UNVERIFIED"),
                "incomplete": sum(1 for x in labelled if not x["audit_label"]),
                "labelled": labelled, "audited": audited,
                "agent": existing.get("agent") or {},
                "files": [str(x) for x in files]}
    payload = {"run": ctx.root.name, "round": r, "generated": utcnow(),
               "field": [str(v) for v in (agg.get("field") or [])],
               "defects": [_json_safe(x) for x in rows],
               "judge_runs": _json_safe(judge_runs)}
    verdicts, info = run_defect_audit_agent(ctx, r, payload, agent_cmd, timeout=timeout)
    labelled = apply_defect_audit(rows, verdicts)
    tp = [x for x in labelled if x["audit_label"] == "TP"]
    fp = [x for x in labelled if x["audit_label"] == "FP"]
    unverified = [x for x in labelled if x["audit_label"] == "UNVERIFIED"]
    incomplete = [x for x in labelled if not x["audit_label"]]
    if not verdicts or not info.get("ok"):
        # A partial or self-contradictory audit is not a successful audit: it is
        # reported with its coverage and never reaches the TP-only family
        # (F-028). Record it ON DISK too (ok False), so a later `decide` can tell
        # "audited and failed" from "never audited" and the submitted verdicts
        # are not lost when the next attempt clears the sandbox (F169).
        # A previous SUCCESS left its TP-only family on disk; remove it first, or
        # the failed record and a successful-looking family contradict each other
        # and a later reader can take the stale family as this attempt's result
        # (F101).
        _remove_audited_defect_reports(ctx, r)
        reason = info.get("error") or "the audit returned no verdict"
        try:
            write_json_atomic(meta_path, {
                "run": ctx.root.name, "round": r, "generated": utcnow(),
                "input_fingerprint": fingerprint, "ok": False,
                "partial": bool(verdicts),
                "rows": len(rows), "tp": len(tp), "fp": len(fp),
                "unverified": len(unverified), "incomplete": len(incomplete),
                "agent": info, "coverage": info.get("coverage") or {},
                "reason": reason,
                "verdicts": [{"defect_id": x["defect_id"], "label": x["audit_label"],
                              "reason": x["audit_reason"]}
                             for x in labelled if x["audit_label"]]})
        except OSError as e:                                     # noqa: BLE001
            print(f"[defect-audit] WARNING: could not record the failed audit at "
                  f"{meta_path}: {e}")
        return {"used": True, "ok": False, "partial": bool(verdicts),
                "rows": len(rows), "tp": len(tp), "fp": len(fp),
                "unverified": len(unverified), "incomplete": len(incomplete),
                "labelled": labelled, "agent": info,
                "coverage": info.get("coverage") or {},
                "reason": reason}
    audited = audited_defect_agg(ctx, r, agg, labelled)
    files = write_defect_audit_reports(ctx, r, agg, labelled, audited=audited)
    meta = {"run": ctx.root.name, "round": r, "generated": utcnow(),
            "input_fingerprint": fingerprint, "ok": True,
            "rows": len(rows), "tp": len(tp), "fp": len(fp),
            "unverified": len(unverified), "incomplete": len(incomplete),
            "agent": info, "files": [str(x) for x in files],
            "verdicts": [{"defect_id": x["defect_id"], "label": x["audit_label"],
                          "reason": x["audit_reason"]}
                         for x in labelled if x["audit_label"]]}
    write_json_atomic(meta_path, meta)
    return {"used": True, "reused": False, "ok": True, "rows": len(rows),
            "tp": len(tp), "fp": len(fp), "unverified": len(unverified),
            "incomplete": len(incomplete),
            "labelled": labelled, "audited": audited, "agent": info,
            "files": [str(x) for x in files] + [str(meta_path)]}
