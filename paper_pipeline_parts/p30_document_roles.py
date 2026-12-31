# Part 30/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals.
# This part carries NO module docstring on purpose: the loader executes every
# part in the paper_refine_pipeline module's own globals, and a module-level
# string literal would REPLACE that module's `__doc__` with this file's text
# (the pre-existing parts made the same choice for the same reason).
#
from __future__ import annotations

# The run's DECLARED DOCUMENT ROLES. A package records which file is the main
# manuscript, which is the cover letter, which is the supplement and which are
# attachments, so no file-NAME heuristic has to guess. The guess is what dropped
# `Pronunciation_Feedback_Research_Article.docx` from every written-surface scan
# in the 2026-12-13 sci-reports run (its name matched the journal-feedback word
# list) while the log still reported `coverage 1007/1007`.
#
# Precedence: the read-only EVIDENCE AREAS (`raw-data/`,
# `human-review-feedback/`, `llm-review-feedback/`) outrank this map, and this
# map outranks every name heuristic. See `is_non_manuscript_rel` in p04.

# The DECLARED document roles a run may record in `pipeline_config.json`.
# `True` means the document is the authors' prose (a written-surface scan may
# measure it); `False` means it is a submission attachment or an evidence file.
# The vocabulary is CLOSED: an unknown role is a validation problem, never a
# silent default, because the whole point of declaring a role is to stop the
# name heuristics from guessing.
DOCUMENT_ROLE_PROSE = {
    "main_manuscript": True,
    "cover_letter": True,
    "supplementary_information": True,
    "response_to_reviewers": False,
    "figure": False,
    "supplementary_file": False,
    "archive": False,
    "evidence": False,
    "other": False,
}

#: The run's declared role map: {document_role_key: (role, submission)}.
_DOCUMENT_ROLE_MAP: dict = {}


def document_role_vocabulary() -> list:
    """The accepted `documents[].role` values, sorted."""
    return sorted(DOCUMENT_ROLE_PROSE)


def document_path_without_token(path) -> str:
    """The declared path with the `-0x…` revision token removed from the file name.

    A declaration is about WHICH document, not which generation. The config
    records token-free names (`upload/submission-data/main.docx`): matching then
    stops depending on the token pass, and two roots' manifests are comparable.
    """
    text = str(path or "").replace("\\", "/").strip()
    # Collapse harmless current-directory spelling without masking traversal.
    if text and ".." not in text.split("/"):
        text = posixpath.normpath(text)
    head, _, name = text.rpartition("/")
    # Use the SAME identity the written-surface lookup uses (`document_role_key`
    # for documents, the conservative token-stripped basename otherwise), so a
    # declared figure/archive attachment is token-free too.
    folded = format_row_document_identity(name) or name
    return f"{head}/{folded}" if head else folded


def parse_document_submission(value) -> tuple:
    """(bool, problem) for a declared `documents[].submission` value.

    Only an explicit boolean (or its documented string/int spelling) declares
    the submitted set; Python truthiness turned the string "false" into True.
    """
    if isinstance(value, bool):
        return value, ""
    if isinstance(value, int) and value in (0, 1):
        return bool(value), ""
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "1", "yes", "on"):
            return True, ""
        if text in ("false", "0", "no", "off"):
            return False, ""
    return True, (f"`submission` must be true or false, got {value!r}")


def validate_document_items(documents) -> tuple:
    """(mapping, problems) for a `documents` value, WITHOUT installing anything.

    `mapping` is `{document_role_key: (role, submission, declared_path)}`. The
    validator is pure so the inference session can check an answer it did not
    install, and so a caller can report a broken map instead of mutating the
    process-wide registry.
    """
    if documents is None:
        return {}, []
    items = documents
    if isinstance(items, dict):
        # Setup writes an EMPTY `documents: {}` when the root declares no
        # roles; that is the canonical no-declarations value. A non-empty
        # documents object without an items list (or items: null) is damaged
        # config, not absent declarations (F40): refuse it instead of silently
        # falling back to name heuristics.
        if not items:
            return {}, []
        if "items" not in items or items.get("items") is None:
            return {}, ["documents object must include an `items` list"]
        items = items.get("items")
    if not isinstance(items, (list, tuple)):
        return {}, [f"documents must be an object with an `items` list or a "
                    f"list; got {type(items).__name__}"]
    mapping, problems = {}, []
    evidence_declared = {}
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            problems.append(f"documents[{i}]: not an object ({type(item).__name__})")
            continue
        path = str(item.get("path") or "").strip()
        role = str(item.get("role") or "").strip().lower()
        if not path:
            problems.append(f"documents[{i}]: no `path`")
            continue
        if role not in DOCUMENT_ROLE_PROSE:
            problems.append(f"documents[{i}]: unknown role {role!r} "
                            f"(accepted: {', '.join(document_role_vocabulary())})")
            continue
        _rel = strip_leading_dot_slash(path.replace("\\", "/"))
        if _rel.startswith("/") or re.match(r"^[A-Za-z]:", _rel) or ".." in _rel.split("/"):
            # The manifest is a PACKAGE-relative map. An absolute or traversing
            # entry would name a file outside the sandbox the stages may read.
            problems.append(f"documents[{i}]: {path!r} is not package-relative")
            continue
        # The lookup key is the document ROLE (a token-folded basename), because
        # the written-surface scans see a bare file name. Two DIFFERENT paths
        # whose basenames fold together would therefore share one entry, so the
        # second one is refused instead of silently shadowing the first.
        path = document_path_without_token(path)
        if is_evidence_rel(path):
            # Evidence areas outrank the role map and are never prose whatever
            # the declaration says. Ignore the entry for the basename-keyed map:
            # an evidence copy (raw-data/x.pdf) would otherwise collide with the
            # submission copy (submit-x/x.pdf), folding to one basename key and
            # making configure_document_roles refuse the WHOLE map (F10). Keep
            # rejecting two different roles for the exact same evidence path.
            _submission, _sub_problem = parse_document_submission(
                item.get("submission", True))
            if _sub_problem:
                problems.append(f"documents[{i}]: {_sub_problem}")
                continue
            previous_ev = evidence_declared.get(path)
            if previous_ev is not None and previous_ev != (role, _submission):
                if previous_ev[0] != role:
                    problems.append(f"documents[{i}]: {path!r} is declared both "
                                    f"{previous_ev[0]!r} and {role!r}")
                elif previous_ev[1] != _submission:
                    problems.append(f"documents[{i}]: {path!r} is declared with "
                                    f"conflicting submission flags "
                                    f"{previous_ev[1]!r} and {_submission!r}")
            else:
                evidence_declared[path] = (role, _submission)
            continue
        key = format_row_document_identity(path) or Path(path).name
        submission, _sub_problem = parse_document_submission(
            item.get("submission", True))
        if _sub_problem:
            problems.append(f"documents[{i}]: {_sub_problem}")
            continue
        previous = mapping.get(key)
        if previous is not None:
            if previous[2] != path:
                problems.append(
                    f"documents[{i}]: {path!r} and {previous[2]!r} fold to the same "
                    f"document key {key!r}; declare the file that is actually scanned")
            elif previous[0] != role:
                problems.append(f"documents[{i}]: {path!r} is declared both "
                                f"{previous[0]!r} and {role!r}")
            elif previous[1] != submission:
                problems.append(
                    f"documents[{i}]: {path!r} is declared with conflicting "
                    f"submission flags {previous[1]!r} and {submission!r}")
            continue
        mapping[key] = (role, submission, path)
    return mapping, problems


def configure_document_roles(documents) -> dict:
    """Install the run's declared document-role map; return what happened.

    `documents` is the config's `documents` value: either the canonical object
    (`{"manifest_version": 1, "items": [...]}`) or a bare list of items. A
    record the validator refuses installs NOTHING: a half-applied map would let
    the scans measure a document the operator excluded (or skip one they
    included), which is worse than running with no map at all.
    """
    global _DOCUMENT_ROLE_MAP
    mapping, problems = validate_document_items(documents)
    if problems:
        _DOCUMENT_ROLE_MAP = {}
        return {"installed": False, "count": 0, "problems": problems}
    _DOCUMENT_ROLE_MAP = mapping
    return {"installed": bool(mapping), "count": len(mapping), "problems": []}


def install_document_roles(ctx) -> dict:
    """Install `ctx.cfg["documents"]` and record the result on the ctx.

    Every command that MEASURES the package calls this once, right after it
    loads the root: the map is a module-level registry (the written-surface
    scans receive a relative path and no ctx), so exactly one root may be
    active per process -- which is how the CLI runs.
    """
    report = configure_document_roles((getattr(ctx, "cfg", None) or {}).get("documents"))
    try:
        ctx.document_roles = report
    except AttributeError:                                            # pragma: no cover
        pass
    return report


def document_role_problems(ctx) -> list:
    """The declared-role problems the config loader recorded, as messages."""
    report = getattr(ctx, "document_roles", None) or {}
    return [str(p) for p in (report.get("problems") or [])]


def refuse_broken_document_roles(ctx, command: str) -> None:
    """Stop a command that MEASURES the package when the role map is invalid.

    A refused map installs nothing, so the run would silently fall back to the
    name heuristics it was declared to replace -- the failure mode the key
    exists to remove. A broken map is a hard stop for `run`/`decide`; the
    read-only commands only report it.
    """
    problems = document_role_problems(ctx)
    if not problems:
        return
    die(f"{command}: pipeline_config.json[\"documents\"] is invalid, so the run "
        f"cannot tell which files are the authors' manuscript:\n  - "
        + "\n  - ".join(problems)
        + "\n       Repair the entry (or delete the `documents` key) and re-run.")


def declared_document_role(rel) -> tuple:
    """(role, submission) for a package path the run DECLARED, else ().

    Match the package-relative path, folding the filename's revision token.
    A basename alone cannot establish the identity of a file in a directory.
    """
    if not _DOCUMENT_ROLE_MAP:
        return ()
    key = format_row_document_identity(rel)
    if not key:
        return ()
    entry = _DOCUMENT_ROLE_MAP.get(key)
    return ((entry[0], entry[1])
            if entry and document_path_without_token(rel) == entry[2] else ())


_LEGACY_MARKER_BYTES_RE = re.compile(rb"\[\s*AUTHOR(?:\s+|\s*-\s*)TO(?:\s+|\s*-\s*)COMPLETE", re.I)


def normalize_handoff_marker_bytes(data) -> bytes:
    """`normalize_handoff_markers` for a byte payload (one publish path)."""
    if not isinstance(data, (bytes, bytearray)):
        return data
    return _LEGACY_MARKER_BYTES_RE.sub(b"[AUTHOR_TO_COMPLETE", bytes(data))
