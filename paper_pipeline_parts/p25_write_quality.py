# Part 25/33 of the pipeline -- executed by the loader in its own globals.
# Mandatory independent quality gates for non-revision LLM authors.
#
# Revision arms use the existing, separately enforced revision-audit chain.
# The executor wrapper covers normal, resumed, conform and add-venue sessions;
# auxiliary read/report and bounded-repair sessions never recurse through it.
# This part is frozen with the rest of paper_pipeline_parts at setup/sync-code.

from __future__ import annotations


def announce_no_bounded_repair(rec: dict, reason: str) -> None:
    """Say, on stdout and therefore in the run log, that no repair was triggered."""
    rid = str((rec or {}).get("id") or "write-quality")
    kind = str((rec or {}).get("kind") or "writer")
    print(f"[audit] {rid} ({kind}): no bounded repair triggered — {reason}")


def announce_no_repairable_rows(rec: dict, reason: str) -> None:
    """Say the audit left no row to repair (a scheduled repair is a no-op)."""
    rid = str((rec or {}).get("id") or "write-quality")
    kind = str((rec or {}).get("kind") or "writer")
    print(f"[audit] {rid} ({kind}): no repairable rows — {reason}")


WRITE_ARTIFACTS = {"response": "response", "response_draft": "response",
                   "template-rewrite": "out", "add-venue": "store",
                   "config-fill": "config", "feedback": "concerns",
                   "rewrite": "rewritten", "integrate": "integrated",
                   # The selected champion is audited as a package before the
                   # pre-repaired/post-repaired comparison.
                   "champion": "champion", "champion_audit": "champion"}
WRITE_QUALITY_DIR = "write_quality"
WRITE_QUALITY_STAGES = ("audit", "repair", "verification")

#: Candidate producers supply diversity/donor material; they are NOT the
#: correction surface (Rule 2). A pre-existing author-level item their audit
#: records (an author decision, missing external evidence, an unrepairable
#: scientific defect) is carried as advisory author work, never a failed
#: candidate. The issue-fixing chain is review -> audit -> revise, not a
#: diversity arm. The audit still fails on the candidate's own mandate rows and
#: on an unresolved repairable row.
CANDIDATE_PRODUCER_KINDS = frozenset({"rewrite", "integrate"})

#: The champion-audit chain shares the advisory author-work contract. The
#: champion is the selected judged candidate and a bounded repair cannot perform
#: author-only work (raw-data regeneration, artwork, licensing, statistics,
#: author decisions, missing external evidence). Those blockers stay on the
#: record as advisory author work and do not withhold a repaired champion whose
#: repairable rows pass verification; an unresolved repairable residual or a
#: repair-introduced regression still withholds it.
ADVISORY_AUTHOR_WORK_KINDS = CANDIDATE_PRODUCER_KINDS | {"champion_audit"}

#: The setup config key that records whether each configurable writer's
#: audit/repair chain is ON. Every configurable auditable stage has a matching
#: `--<name>-audit on|off` CLI option; the writer's run record carries the
#: resolved value in `write_audit` so the executor and every acceptance gate
#: read the same decision. The response writer's internal write-audit chain is
#: always on and has no option, so its record carries `write_audit: on`.
WRITE_AUDIT_CONFIG_KEYS = {
    "response_draft": "response_draft_audit",
    "template-rewrite": "template_audit",
    "add-venue": "add_venue_audit",
    "config-fill": "config_audit",
    "feedback": "feedback_audit",
    "rewrite": "rewrite_audit",
    "integrate": "integrate_audit",
    "champion": "champion_audit",
    "champion_audit": "champion_audit",
}
_WRITE_AUDIT_OFF = {"off", "0", "no", "false", "none"}
_WRITE_AUDIT_BOTH = {"on-with-both-judged"}
_WRITE_AUDIT_DEFAULT_ON = frozenset({"champion_audit", "revision_audit_chain",
                                     "review_finding_filtering"})
_WRITE_AUDIT_DEFAULT_BOTH = frozenset({"champion_audit", "revision_audit_chain"})
# Audits whose pre/post artifacts are both judgeable manuscript/package
# versions. Every other audit accepts `on-with-both-judged` in the CLI grammar
# but records a named gap instead of pretending a pair panel exists.
AUDIT_BOTH_JUDGED_APPLICABLE = frozenset({
    "champion_audit", "revision_audit_chain", "template_audit",
    "rewrite_audit", "integrate_audit",
})
# Pair panels implemented for every applicable audit: the champion and revision
# panels, plus the report-only rewrite/integrate/conform panels.
AUDIT_BOTH_JUDGED_IMPLEMENTED = frozenset(AUDIT_BOTH_JUDGED_APPLICABLE)
ALL_AUDIT_CONFIG_KEYS = (
    "champion_audit", "revision_audit_chain", "concern_audit", "response_audit",
    "config_audit", "add_venue_audit", "template_audit",
    "response_draft_audit", "feedback_audit", "rewrite_audit", "integrate_audit",
)


def audit_both_judged_gaps(ctx=None, args=None, cfg=None) -> list:
    """Named gaps for `on-with-both-judged` on a non-judgeable audit."""
    out = []
    for key in ALL_AUDIT_CONFIG_KEYS:
        if write_audit_policy(ctx, args, key, cfg=cfg) != "on-with-both-judged":
            continue
        if key not in AUDIT_BOTH_JUDGED_APPLICABLE:
            out.append(f"{key}=on-with-both-judged -> no manuscript pre/post pair; "
                       f"the audit runs as on and no pair panel is recorded")
        elif key not in AUDIT_BOTH_JUDGED_IMPLEMENTED:
            out.append(f"{key}=on-with-both-judged -> pair panel not implemented for "
                       f"this stage; the audit runs as on and no pair panel is recorded")
    return out


def _write_audit_state(value, setting=None) -> str:
    """Resolve one audit policy value to off / on / on-with-both-judged."""
    if value is None:
        if setting in _WRITE_AUDIT_DEFAULT_BOTH:
            return "on-with-both-judged"
        return "on" if setting in _WRITE_AUDIT_DEFAULT_ON else "off"
    if isinstance(value, bool):
        return "on" if value else "off"
    raw = str(value).strip().lower()
    if raw in _WRITE_AUDIT_OFF:
        return "off"
    if raw in _WRITE_AUDIT_BOTH:
        return "on-with-both-judged"
    return "on"


def write_audit_off_value(value) -> bool:
    """The one parser for an audit-policy value (absent/None means ON)."""
    if value is None:
        return False
    if isinstance(value, bool):
        return not value
    return str(value).strip().lower() in _WRITE_AUDIT_OFF


def write_audit_policy(ctx=None, args=None, setting: str = None, cfg=None) -> str:
    """Resolve one writer-audit policy: explicit invocation > root config > OFF.

    The default flipped on 2026-12-20: the champion audit, the revision audit
    and review-finding filtering are the only default diagnostics. The other
    writer-audit gates remain available through their explicit switches.

    `ctx` may be a Ctx, a config dict, or a sandbox/root Path. An invocation
    option that was not supplied must defer to the root's setup choice (an
    argparse default of `on` would otherwise silently override `--*-audit off`
    recorded on the root).

    The response writer's internal write-audit chain is always on and has no
    option or config key; the historical `response`/`response_writer_audit`
    setting names resolve to `on` for old callers.
    """
    if setting in ("response", "response_writer_audit"):
        return "on"
    if args is not None and setting and hasattr(args, setting):
        value = getattr(args, setting)
        if value is not None:
            return _write_audit_state(value, setting)
    if cfg is None:
        if isinstance(ctx, dict):
            cfg = ctx
        else:
            cfg = getattr(ctx, "cfg", None) if ctx is not None else None
    if not isinstance(cfg, dict) and ctx is not None:
        try:
            root = _enclosing_run_root(Path(str(ctx)))
            if root is not None:
                data = read_json(root / "pipeline_config.json", revive=False, lenient=True)
                if isinstance(data, dict):
                    cfg = data
        except (OSError, TypeError, ValueError):
            cfg = None
    if isinstance(cfg, dict) and setting and setting in cfg:
        return _write_audit_state(cfg.get(setting), setting)
    # The documented ON-by-default diagnostics keep their default when a
    # legacy/partial config omits the key; every other configurable writer audit
    # is OFF. The response writer's internal chain has no key and is always on.
    if setting in _WRITE_AUDIT_DEFAULT_BOTH:
        return "on-with-both-judged"
    if setting in _WRITE_AUDIT_DEFAULT_ON:
        return "on"
    return "off"


def write_audit_policy_for_kind(ctx=None, args=None, kind: str = "") -> str:
    """The writer-audit policy for a writer kind."""
    if kind == "response":
        return "on"
    return write_audit_policy(ctx, args, WRITE_AUDIT_CONFIG_KEYS.get(kind))


def _write_manifest(root: Path) -> dict:
    """An exact regular-file inventory; links/special files cannot hide edits."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"not a regular artifact directory: {root}")
    # `Path.rglob` SWALLOWS a PermissionError while descending, so an unreadable
    # subtree used to vanish from the "exact regular-file inventory" and two
    # different bytes sets could compare equal. Probe with os.walk (whose
    # onerror runs) and refuse an incomplete inventory instead (F18).
    _walk_errors: list = []
    for _r, _d, _f in os.walk(root, onerror=_walk_errors.append):
        pass
    if _walk_errors:
        first = _walk_errors[0]
        raise ValueError(f"unreadable directory in authoring artifact: "
                         f"{getattr(first, 'filename', None) or first}")
    files = {}
    for entry in sorted(root.rglob("*")):
        if entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise ValueError(f"link or special file in authoring artifact: {entry}")
        if entry.is_file():
            files[entry.relative_to(root).as_posix()] = sha256_file(entry)
    return files


def _write_digest(root: Path) -> str:
    return hashlib.sha256(json.dumps(_write_manifest(root), sort_keys=True).encode()).hexdigest()


def _write_owned_digest(root: Path) -> str:
    # Difference-tracking copies are deterministic orchestrator auxiliaries,
    # never the authored artifact, submitted corpus or a scored improvement.
    # The audit's own `write_quality/` record is bookkeeping, not authored
    # bytes: a store-less staging (the legacy add-venue root layout) is audited
    # in place, and the record must not change the digest it certifies.
    # Pipeline bookkeeping reports and non-shippable junk are rewritten or
    # removed by postchecks AFTER this digest seals the authored bytes:
    # MANUAL_TODO.csv is regenerated by `manual_todo_gate`, and the
    # non-shippable sweep deletes work/__pycache__/*.pyc. Hashing them made
    # every such writer permanently stale at decide even though the authored
    # artifact (and its published bytes) is unchanged.
    owned = {rel: digest for rel, digest in _write_manifest(root).items()
             if not _is_aux_doc(Path(rel).name)
             and not is_bookkeeping_name(Path(rel).name)
             and not is_non_shippable_name(Path(rel).name)
             and not rel.startswith(WRITE_QUALITY_DIR + "/")}
    return hashlib.sha256(json.dumps(owned, sort_keys=True).encode()).hexdigest()


def _write_input_names(sb: Path, output: str) -> set:
    """Writer-input root entries, excluding pipeline reports and scratch.

    A writer postcheck adds its own reports (`FORMAT_FIX_*`, `CODE_SCANS_*`,
    `PKG2_*`) to the sandbox root after the audit seals the receipt. They are
    bookkeeping, not writer inputs, and must not make the provenance stale.
    """
    return {p.name for p in sb.iterdir()
            if p.name not in (WRITE_QUALITY_DIR, output)
            and not p.name.startswith("_")
            and not is_bookkeeping_name(p.name)
            and not is_non_shippable_name(p.name)
            and not _is_aux_doc(p.name)}


def _write_input_digests(sb: Path, output: str) -> dict:
    return {name: _write_input_digest(sb / name)
            for name in sorted(_write_input_names(sb, output))}


def _write_copy(source: Path, destination: Path) -> None:
    _write_manifest(source)
    shutil.copytree(source, destination)


def _write_input_digest(root: Path) -> str:
    """Read-only pipeline inputs may contain the pipeline's evidence aliases.

    Inventory both link targets and their bytes, refuse cycles/special files,
    and materialize aliases as ordinary copies in independent sandboxes.
    Authored artifacts themselves still reject every symlink.
    """
    entries = {}
    root = Path(root)
    try:
        root_real = root.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"unreadable writer-input root: {root}") from exc
    anchor = _enclosing_run_root(root.parent)
    anchor_real = anchor.resolve() if anchor is not None else root_real
    if root.is_symlink():
        # A top-level input alias is legal only in the one canonical evidence
        # shape the pipeline creates (`<root>/non-revised/<area>`). Without
        # this proof, resolving the link first would make every outside alias
        # look contained in itself.
        allowed = (is_canonical_evidence_link(root, anchor) if anchor is not None
                   else _evidence_link_shape_ok(root))
        if not allowed:
            raise ValueError(f"refusing to hash through a non-canonical writer-input "
                             f"link: {root}")

    def visit(path, rel, ancestors):
        if path.is_symlink():
            entries[rel + ":link"] = os.readlink(path)
            try:
                target = path.resolve(strict=True)
            except (OSError, RuntimeError) as exc:
                raise ValueError(f"broken/unreadable writer-input link {path}: {exc}") from exc
            # Materialize an alias as an ordinary copy: hash/descend through the
            # RESOLVED target so the no-follow readers do not refuse a
            # legitimate nested alias (F44-20261126). A nested link that escapes
            # the evidence area is not materialized.
            if path != root:
                # A nested alias may point at this sandbox's own tree or at the
                # run root's read-only stores (`<root>/non-revised/<area>`); it
                # may not escape the run root.
                try:
                    target.relative_to(anchor_real)
                except ValueError:
                    raise ValueError(f"writer-input link {path} escapes the run "
                                     f"root") from None
            path = target
        if path.is_dir():
            real = path.resolve()
            if real in ancestors:
                raise ValueError("cycle in read-only writer inputs")
            for child in sorted(path.iterdir()):
                visit(child, rel + "/" + child.name, ancestors | {real})
        elif path.is_file():
            entries[rel] = sha256_file(path)
        else:
            raise ValueError(f"unreadable/special writer input: {path}")

    visit(root, ".", set())
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def _write_read_json(path: Path):
    text = read_text_bounded(path)
    if text is None:
        raise ValueError(f"missing or unreadable {path.name}")
    return json.loads(text)


def _normalize_blocked_item(item):
    """One blocked/author-work item in the single object schema (F06).

    Legacy audits emitted bare strings and dicts with different alias keys
    (`note`/`item` for the issue, `where`/`topic` for the location, `kind` for
    the type). Consumers need one shape and the warning extractor needs an id
    and content for every item: map the aliases onto the canonical keys, derive
    a deterministic id when absent, require a non-empty content field, and
    preserve every other field for migration/reporting.
    """
    if isinstance(item, dict):
        if not item:
            raise ValueError("audit blocked item object must not be empty")
        norm = dict(item)
        # Map the known legacy aliases to the canonical object schema only when
        # the canonical key is absent/empty; pop the alias so the canonical
        # record has one source of truth while unknown fields are preserved.
        if not isinstance(norm.get("issue"), str) or not norm.get("issue", "").strip():
            for alias in ("note", "item"):
                _v = norm.get(alias)
                if isinstance(_v, str) and _v.strip():
                    norm["issue"] = _v.strip()
                    norm.pop(alias, None)
                    break
        if not isinstance(norm.get("location"), str) or not norm.get("location", "").strip():
            for alias in ("where", "topic"):
                _v = norm.get(alias)
                if isinstance(_v, str) and _v.strip():
                    norm["location"] = _v.strip()
                    norm.pop(alias, None)
                    break
        if not isinstance(norm.get("type"), str) or not norm.get("type", "").strip():
            _kind = norm.get("kind")
            if isinstance(_kind, str) and _kind.strip():
                norm["type"] = _kind.strip()
                norm.pop("kind", None)
        # A plan-row-shaped dict (the verification residual passes rows here)
        # has no `issue`; accept its own descriptive fields as the content.
        _issue = norm.get("issue")
        if _issue is not None and not isinstance(_issue, str):
            raise ValueError("audit blocked item `issue` must be a string")
        if not (_issue or "").strip():
            for key in ("wrong", "correct", "edit", "evidence", "action", "summary"):
                _v = norm.get(key)
                if isinstance(_v, str) and _v.strip():
                    norm["issue"] = _v.strip()
                    break
        if not isinstance(norm.get("issue"), str) or not norm["issue"].strip():
            raise ValueError("audit blocked item object needs a non-empty `issue` "
                             "(legacy `note`/`item` is accepted)")
        _id = norm.get("id")
        if _id is not None and not isinstance(_id, str):
            raise ValueError("audit blocked item `id` must be a string")
        if not (_id or "").strip():
            basis = json.dumps(
                {k: norm[k] for k in sorted(norm)
                 if k not in ("id", "kind", "where", "topic")},
                sort_keys=True, ensure_ascii=False, default=str)
            digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:8].upper()
            norm["id"] = f"B-{digest}"
        else:
            norm["id"] = _id.strip()
        return norm
    if isinstance(item, str):
        text = item.strip()
        if not text:
            raise ValueError("audit blocked item text must not be empty")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8].upper()
        return {"id": f"B-{digest}", "issue": text}
    raise ValueError("audit blocked items must be objects or non-empty strings")


def _is_carried_author_note(item) -> bool:
    """True for an explicitly pre-existing author note carried across rounds.

    A champion audit records author decisions/missing evidence in `blocked`,
    including notes that are byte-identical to the round base (`type:
    "carried_author_note"`). Those are author work, not a defect of the
    champion package, so they must not terminally block the round from being
    decided (F01). Genuine verification gaps keep their terminal block.
    """
    return (isinstance(item, dict)
            and str(item.get("type") or "").strip().lower()
            == "carried_author_note")


def _blocked_item_identity(item) -> tuple:
    if isinstance(item, dict):
        _id = item.get("id")
        if _id:
            return ("id", str(_id))
        try:
            return ("value", json.dumps(item, sort_keys=True, ensure_ascii=False))
        except (TypeError, ValueError):
            return ("value", repr(item))
    return ("value", str(item))


def _normalize_blocked_list(items) -> list:
    if not isinstance(items, list):
        raise ValueError("audit blocked/manual items must be a list")
    out, seen = [], set()
    for item in items:
        norm = _normalize_blocked_item(item)
        key = _blocked_item_identity(norm)
        if key not in seen:
            seen.add(key)
            out.append(norm)
    return out


def _write_plan(path: Path, artifact: Path) -> list:
    data = _write_read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValueError("audit must return an object with a rows list")
    # A failed/missing scientific prerequisite is not an empty, passing audit.
    _normalize_blocked_list(data.get("blocked", []))
    # A valid AUDIT.json with rows=[] and a non-empty blocked list is a
    # COMPLETED audit that needs author work, not a malformed artifact: raising
    # here made _write_session retry the auditor (with the list cut at 400
    # characters), and a later empty-blocked retry silently dropped the manual
    # findings. Audit validation accepts the shape; audit_write_output then
    # reports the full blocked list as a deterministic, non-retryable outcome
    # (or carries it as advisory author work for a diversity candidate).
    seen = set()

    def _derived_render_companion(rel_path: str, comp_path: str) -> bool:
        """True when `comp_path` is a derived compiled PDF of `rel_path`'s
        editable source family (including a TeX master that \\input's it).

        The bounded repair check already admits such a rebuilt PDF as a derived
        render (F06); the plan validator must agree or the auditor's plan is
        rejected before repair can run (F03).
        """
        if Path(comp_path).suffix.lower() != ".pdf":
            return False
        src_suffix = Path(rel_path).suffix.lower()
        if src_suffix not in (".tex", ".ltx", ".docx", ".doc"):
            return False
        fam = _repair_stem_family(rel_path)
        if not fam:
            return False
        if _repair_stem_family(comp_path) == fam:
            return True
        if src_suffix not in (".tex", ".ltx"):
            return False
        try:
            tex_files = {p.relative_to(artifact).as_posix()
                         for p in artifact.rglob("*")
                         if p.is_file() and p.suffix.lower() in (".tex", ".ltx")}
        except OSError:
            return False
        tex_files.add(rel_path)
        return _repair_stem_family(comp_path) in _repair_tex_include_families(
            artifact, tex_files, {fam})

    for row in data["rows"]:
        if not isinstance(row, dict):
            raise ValueError("audit row is not an object")
        if any(not isinstance(row.get(k), str) for k in
               ("id", "file", "location", "wrong", "correct", "basis", "edit", "evidence")):
            raise ValueError("incomplete audit row")
        rid, rel = row["id"], row["file"]
        if not rid.strip() or rid in seen or not rel.strip() or _unsafe_package_rel(rel):
            raise ValueError("duplicate audit id or unsafe artifact path")
        if "\\" in rel or strip_leading_dot_slash(rel) != rel:
            raise ValueError("audit paths must be canonical artifact-relative paths")
        if any(not row[k].strip() for k in ("location", "basis", "edit", "evidence")):
            raise ValueError("audit row has no deciding evidence or proposed edit")
        if not (row["wrong"].strip() or row["correct"].strip()):
            raise ValueError("audit row describes no locatable change")
        target = artifact / rel
        if target.is_symlink() or (target.exists() and not target.is_file()):
            raise ValueError("audit row must name one regular file")
        # Optional bookkeeping companions this correction also updates. They
        # must be explicit artifact-relative regular files; the repair pass
        # authorizes only these (never an unlisted free-text path) (F05).
        companions = row.get("companion_files")
        if companions is not None:
            if not isinstance(companions, list) or any(
                    not isinstance(c, str) for c in companions):
                raise ValueError("audit row companion_files must be a list of "
                                 "artifact-relative paths")
            seen_comp = set()
            for comp in companions:
                if (not comp.strip() or _unsafe_package_rel(comp)
                        or "\\" in comp or strip_leading_dot_slash(comp) != comp):
                    raise ValueError("audit row companion_files holds an unsafe path")
                if comp == rel:
                    raise ValueError("audit row companion_files must not repeat its own file")
                if comp in seen_comp:
                    raise ValueError("audit row companion_files has a duplicate path")
                ctarget = artifact / comp
                if ctarget.is_symlink() or not ctarget.is_file():
                    raise ValueError("audit row companion_files must name an existing "
                                     "regular file")
                if (not _repair_bookkeeping_rel(comp)
                        and not _derived_render_companion(rel, comp)):
                    raise ValueError("audit row companion_files may name only bookkeeping "
                                     "files")
                seen_comp.add(comp)
        seen.add(rid)
    if data["rows"]:
        _literal = repair_plan_literal_problems(artifact, data["rows"],
                                                base_dir=artifact)
        if _literal:
            raise ValueError("; ".join(_literal[:3]))
        _nesting = repair_plan_nesting_problems(artifact, data["rows"],
                                                base_dir=artifact)
        if _nesting:
            raise ValueError("; ".join(_nesting[:3]))
    return data["rows"]


def _write_mandate(kind: str, parent=None) -> str:
    if kind == "config-fill" and isinstance(parent, dict) \
            and str(parent.get("config_fill_mode") or "") in ("venue", "documents", "article-type"):
        _mode = str(parent.get("config_fill_mode") or "")
        if _mode == "documents":
            return ("Check the document-role config record against the package file "
                    "list and each file's own excerpt/evidence under inputs/. The venue "
                    "and journal are already decided; do not change them and ignore any "
                    "stray article_type value. Every declared role must be supported by "
                    "that file's own content; a file the evidence cannot place is "
                    "`other`, never a guessed role. Repair ONLY the config record; never "
                    "invent a role, a venue requirement or a journal fact.")
        if _mode == "article-type":
            return ("Check the article-type config record against the package evidence "
                    "and the installed/fixed venue catalogue under inputs/. The venue "
                    "and journal are already decided; do not change them. The record "
                    "MUST carry an `article_type` that is one of that venue profile's "
                    "real types and is the best type the manuscript evidence supports "
                    "(a missing article_type is a defect here; an invented or "
                    "placeholder type, or a type from another profile's vocabulary, "
                    "is a defect). Ignore any stray `documents` value. Repair ONLY the "
                    "config record; never invent a role, a venue requirement or a "
                    "journal fact.")
        return ("Check the venue/journal config record against the package evidence "
                "and the installed venue catalogue under inputs/. The venue id must be "
                "one the catalogue lists; the journal must be supported by the "
                "manuscript evidence. This stage selects the venue and journal ONLY: "
                "an `article_type` is selected by a later config-fill stage against the "
                "final venue profile's real types, so a record carrying no article_type "
                "is correct; ignore any stray article_type value. IF the record also "
                "carries `documents`, every role must be supported by that file's own "
                "content; a record without `documents` is not a defect. Repair ONLY the "
                "config record; never invent a role, a venue requirement or a journal "
                "fact.")
    return {
        "champion_audit": "Check the selected champion package against the round base, the "
                           "frozen review findings and dispositions (including the guided "
                           "review's open-ended X-* findings with free-form class labels), and "
                           "the source hierarchy. "
                           "Verify that the champion preserves facts, values and scope, that "
                           "every claimed repair is actually present and supportable, and that "
                           "no new defect was introduced. Repair ONLY the champion package; "
                           "never edit the base, evidence, a prior candidate or any published "
                           "pin/winner.",
        "champion": "Check the selected champion package against the round base, the frozen "
                    "review findings and dispositions (including the guided review's open-ended "
                    "X-* findings with free-form class labels), and the source hierarchy. Verify that "
                    "the champion preserves facts, values and scope, that every claimed repair "
                    "is actually present and supportable, and that no new defect was introduced. "
                    "Repair ONLY the champion package; never edit the base, evidence, a prior "
                    "candidate or any published pin/winner.",
        "response": "Check every concern against the final manuscript, original feedback, "
                    "revision ledger and response map. Verify verbatim quotations, exact change "
                    "locations, truthful resolution claims and new-data citations. Repair ONLY "
                    "the response letter/map; never edit the manuscript or invent results.",
        "template-rewrite": "Check the source against the conformed package and the recorded "
                            "venue/template instructions: preserve scientific meaning, facts, "
                            "documents, figures, references and live fields. Check actual venue "
                            "compliance. Repair ONLY the conformed artifact; source/templates "
                            "and venue rules are immutable.",
        "add-venue": "Check the staged venue profile, README row and downloaded sources against "
                     "the writer's original instructions and authoritative journal evidence. "
                     "Do not invent venue requirements. Repair ONLY the staged artifact; never "
                     "modify the published venue store. Missing evidence is blocked/manual.",
        "config-fill": "Check the filled venue/journal/article-type record against the package "
                       "evidence and the installed venue catalogue under inputs/. The venue id "
                       "must be one the catalogue lists. IF the record carries `article_type`, "
                       "it must belong to that venue and be the best type the manuscript "
                       "evidence supports (a narrative review cannot be recorded as a research "
                       "article when the venue carries a review type; it must not be a "
                       "placeholder chosen from another profile's vocabulary). A venue/journal-"
                       "only fill without `article_type` is not a defect: the later config-fill "
                       "mode selects the article type from the final venue's real types. "
                       "IF the record also carries `documents`, "
                       "every role must be supported by that file's own content; a record "
                       "without `documents` is not a defect (the write session asks for roles "
                       "only when the run has none). Repair ONLY the config record; never "
                       "invent a role, a venue requirement or a journal fact. A value the "
                       "evidence cannot support is blocked/manual, never guessed.",
        "response_draft": "Check the point-by-point response DRAFT plan against the admitted "
                          "concern ledger, the staged feedback and the base: exactly one block "
                          "per concern id, the Comment quote verbatim from the feedback text/"
                          "ledger, the intended answer supported by the base and evidence, "
                          "planned-change paths real, and no completed-work claim. Repair ONLY "
                          "the draft letter/map; never the manuscript, ledger, feedback or base.",
        "feedback": "Check the enumerated concern ledger against the staged feedback files/text, "
                    "the seed and the base: every seed covered, every concern quote verbatim "
                    "from a named source, the attribution supported, no invented, omitted or "
                    "merged demand, and every disposition supported. Repair ONLY the concern "
                    "ledger; never the manuscript, base or feedback.",
        "rewrite": "Check the rewritten candidate against the base and the rewrite mandate: the "
                   "same documents, claims, data and conclusions; no new finding, fact or "
                   "citation invented; no source-hierarchy conflict silently resolved; every "
                   "problems-surfaced item recorded. The rewrite consumes no finding list: "
                   "audit it against its own rewrite mandate, not against the review's "
                   "open-ended findings. Repair ONLY the rewritten package; never the base, "
                   "source or pristine evidence.",
        "integrate": "Check the integrated candidate against the base, the named donor packages "
                     "and the integration ledger (including the guided review's open-ended X-* "
                     "findings with free-form class labels): only confirmed donor items are ported or "
                     "mechanically merged under the source hierarchy, no third reading is "
                     "invented, every frozen X-* id is reconciled (a dropped id included), and "
                     "base content is preserved. Repair ONLY the integrated package; never the "
                     "base or donors.",
        "revise": "Check the final revised package against base, findings, dispositions and "
                  "revision/repair ledgers. Verify fixes, factual preservation, edit scope and "
                  "introduced regressions. In major/minor modes stay inside admitted concerns "
                  "and regressions caused by their edits; do not conduct a general review."
    }[kind]


#: Key for write-quality receipts.  A receipt lives in the agent-writable
#: sandbox, so its `status: done` cannot be trusted on shape alone: a stage
#: could pre-create the receipt and an empty session tree with the matching
#: digest and skip the independent auditor (F09).  The key is persisted in an
#: OPERATOR-owned state directory OUTSIDE the run root so a file planted in the
#: root/agent-writable tree cannot choose the key (F50/R04), while a receipt
#: written by an earlier `conform`/`add-venue` process is still authentic in a
#: later one (a process-local key rejected the orchestrator's own completed
#: audit and forced `--publish-only`/manual adoption to re-run an agent). A
#: hand-written receipt has no MAC for that operator key and is still refused.
_WRITE_RECEIPT_KEY = secrets.token_bytes(32)
_WRITE_RECEIPT_KEY_NAME = ".write_quality_receipt_key"
_WRITE_RECEIPT_KEY_DIR = "write-receipt-keys"
_WRITE_RECEIPT_MAC = "_pipeline_receipt_mac"


def _write_receipt_key_path(anchor: Path):
    """The operator-owned key file for `anchor`, or None when there is no
    persistent operator store to anchor it to.

    The key is kept OUTSIDE every run root (under the operator's state
    directory, keyed by the resolved run-root/profiles path) so planting a
    regular 32-byte file at the old `<root>/.write_quality_receipt_key` path
    cannot become the HMAC key (F50/R04).
    """
    try:
        root = _enclosing_run_root(anchor)
    except (OSError, RuntimeError):
        root = None
    if root is not None:
        scope = root
    else:
        p = Path(anchor)
        # A no-root add-venue staging lives at <profiles_dir>/.add-venue/<run>/;
        # <profiles_dir> is the operator's store, not the agent-writable sandbox.
        if p.parent.name != ".add-venue":
            return None
        scope = p.parent.parent
    candidates = []
    env_base = os.environ.get("XDG_STATE_HOME")
    if env_base:
        candidates.append(Path(env_base).expanduser() / "paper-refine"
                          / _WRITE_RECEIPT_KEY_DIR)
    try:
        home = Path.home()
        candidates.append(home / ".local" / "state" / "paper-refine"
                          / _WRITE_RECEIPT_KEY_DIR)
        candidates.append(home / ".cache" / "paper-refine"
                          / _WRITE_RECEIPT_KEY_DIR)
    except (OSError, RuntimeError, KeyError):
        pass
    try:
        uid = getattr(os, "getuid", lambda: 0)()
        candidates.append(Path(tempfile.gettempdir())
                          / f"paper-refine-{uid}-{_WRITE_RECEIPT_KEY_DIR}")
    except (OSError, RuntimeError):
        pass
    try:
        token = hashlib.sha256(str(scope.resolve()).encode("utf-8")).hexdigest()
    except (OSError, RuntimeError, ValueError):
        return None
    for directory in candidates:
        if is_within(directory, scope):
            # Never keep the key inside the run/agent-writable tree.
            continue
        # An existing VALID key in this directory needs only READ access, so a
        # read-only operator state dir must still be selected (F30).
        _key_path = directory / f"{token}.key"
        try:
            _dst = os.lstat(directory)
        except OSError:
            _dst = None
        if (_dst is not None and stat.S_ISDIR(_dst.st_mode)
                and _dst.st_uid == getattr(os, "geteuid", lambda: _dst.st_uid)()):
            try:
                _kst = os.lstat(_key_path)
            except OSError:
                _kst = None
            if (_kst is not None and stat.S_ISREG(_kst.st_mode)
                    and _kst.st_size == 32
                    and _kst.st_uid == getattr(os, "geteuid", lambda: _kst.st_uid)()
                    and not (stat.S_IMODE(_kst.st_mode) & 0o077)
                    and getattr(_kst, "st_nlink", 1) == 1):
                return _key_path
        try:
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            st = os.lstat(directory)
            if (not stat.S_ISDIR(st.st_mode)
                    or st.st_uid != getattr(os, "geteuid", lambda: st.st_uid)()):
                continue
            if stat.S_IMODE(st.st_mode) & 0o077:
                os.chmod(directory, 0o700)
            # An existing read-only directory passes mkdir(exist_ok=True) and
            # the lstat/owner check, so it used to be selected and every
            # key create then failed to the process-local fallback (F02).
            # Probe that this directory is actually writable and continue to
            # the next candidate (the temp dir) when it is not.
            _probe = directory / (f".write-probe-{os.getpid()}-"
                                  f"{secrets.token_hex(4)}")
            try:
                _fd = os.open(str(_probe), os.O_WRONLY | os.O_CREAT | os.O_EXCL
                              | getattr(os, "O_NOFOLLOW", 0), 0o600)
            except OSError:
                continue
            try:
                os.close(_fd)
            finally:
                try:
                    _probe.unlink()
                except OSError:
                    pass
        except (OSError, RuntimeError, ValueError):
            continue
        return directory / f"{token}.key"
    return None


def _write_receipt_key(anchor: Path) -> bytes:
    """The per-root 32-byte HMAC key, opened without following the entry.

    The key file lives in the operator's state directory (never in the run
    root), where an attacker-controlled symlink, non-regular FIFO, oversized
    file or wrong-owner/permissive file must never be accepted as key material
    (it could leak or choose the key and forge a `done` receipt) and must never
    block the pipeline (F50/R04). A regular 32-byte file owned by the current
    user with no group/other permissions and a single link is read through an
    O_NOFOLLOW|O_NONBLOCK descriptor with an fstat check; any other existing
    entry fails closed to the process-local key. Only a missing path is created,
    atomically with O_EXCL and owner-only permissions.
    """
    path = _write_receipt_key_path(anchor)
    if path is None:
        return _WRITE_RECEIPT_KEY

    def _read_existing():
        """(key, entry_present). key is None when missing or unsafe."""
        flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
        try:
            fd = os.open(str(path), flags)
        except FileNotFoundError:
            return None, False
        except OSError:
            return None, True
        try:
            st = os.fstat(fd)
            if (not stat.S_ISREG(st.st_mode) or st.st_size != 32
                    or st.st_uid != getattr(os, "geteuid", lambda: st.st_uid)()
                    or stat.S_IMODE(st.st_mode) & 0o077
                    or getattr(st, "st_nlink", 1) != 1):
                return None, True
            chunks, remaining = [], 33
            while remaining > 0:
                chunk = os.read(fd, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            data = b"".join(chunks)
            if len(data) != 32:
                return None, True
            return data, True
        except OSError:
            return None, True
        finally:
            try:
                os.close(fd)
            except OSError:
                pass

    data, present = _read_existing()
    if data is not None:
        return data
    if present:
        # Symlink/FIFO/directory/wrong-size/wrong-mode/unreadable entry: never
        # use its bytes and never replace it through a link; fail closed.
        return _WRITE_RECEIPT_KEY
    token = secrets.token_bytes(32)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except FileExistsError:
        # A concurrent writer created it; trust only a valid regular 32-byte
        # key, otherwise stay on the process-local fallback.
        data, _present = _read_existing()
        return data if data is not None else _WRITE_RECEIPT_KEY
    except OSError:
        # An unwritable root must not make an otherwise valid audit fail:
        # fall back to the process-local key (a receipt from another process
        # is then simply not reusable).
        return _WRITE_RECEIPT_KEY
    try:
        written = 0
        while written < len(token):
            n = os.write(fd, token[written:])
            if n <= 0:
                raise OSError("short write of the receipt key")
            written += n
    except OSError:
        try:
            os.close(fd)
        except OSError:
            pass
        return _WRITE_RECEIPT_KEY
    try:
        os.close(fd)
    except OSError:
        pass
    return token


def _write_receipt_mac(receipt: dict, anchor: Path) -> str:
    body = {k: v for k, v in receipt.items() if k != _WRITE_RECEIPT_MAC}
    payload = json.dumps(body, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("utf-8")
    return hmac.new(_write_receipt_key(anchor), payload, hashlib.sha256).hexdigest()


def _write_receipt_authentic(receipt: dict, anchor: Path) -> bool:
    mac = receipt.get(_WRITE_RECEIPT_MAC)
    return (isinstance(mac, str) and bool(mac)
            and hmac.compare_digest(mac, _write_receipt_mac(receipt, anchor)))


def _quality_stage_receipt(session: Path) -> Path:
    return session.parent / f"{session.name}.json"


def _quality_input_digest(session: Path) -> dict:
    return {rel: _write_digest(session / rel) for rel in ("artifact", "inputs")}


def write_retry_policy(retries, retry_backoff=None, retry_backoff_max=None) -> dict:
    """One write-session retry policy carrying BOTH per-kind budgets.

    `_write_session` reads `harness_retries` with a DEFAULTS fallback. Every
    builder used to store only `retries`, so an explicit `--retries 1` still
    granted seven harness attempts (F10). Retry limits are centralized here so
    no builder can omit the harness budget again.
    """
    content_retries, harness_retries = retry_limits(retries)
    return {"retries": content_retries, "harness_retries": harness_retries,
            "retry_backoff": (DEFAULTS["retry_backoff"]
                              if retry_backoff is None else retry_backoff),
            "retry_backoff_max": (DEFAULTS["retry_backoff_max"]
                                  if retry_backoff_max is None else retry_backoff_max)}


def write_retry_policy_from(args) -> dict:
    """The policy for a command whose options carry the retry flags."""
    return write_retry_policy(
        getattr(args, "retries", DEFAULTS["retries"]),
        getattr(args, "retry_backoff", DEFAULTS["retry_backoff"]),
        getattr(args, "retry_backoff_max", DEFAULTS["retry_backoff_max"]))


def _write_session(session: Path, parent: dict, cmd: list, timeout: int,
                   prompt: str, stage: str, prepare, check, *, selected=None):
    """Run one role, or verify and reuse its recorded output for a later role."""
    receipt = _quality_stage_receipt(session)
    previous = read_json(receipt, revive=False, lenient=True) or {}
    if not isinstance(previous, dict):
        raise ValueError(f"malformed quality receipt: {receipt}")
    if previous and not _write_receipt_authentic(previous, session):
        # Agent-writable sandbox: an unauthenticated receipt is data, not the
        # orchestrator's record. Ignore its claims and run the audit (F09).
        previous = {}
    auxiliary = {"id": f"{parent['id']}_{stage}", "kind": stage,
                 "round": parent.get("round", 0), "status": "running"}
    if (previous.get("status") == "done" and session.is_dir()
            and not session.is_symlink()
            and previous.get("output_digest") == _write_digest(session)):
        return previous.get("checked"), previous["metadata"]
    if selected is not None and selected != session.name:
        raise DepsNotMet(f"{auxiliary['id']} needs to pass before {selected} can run")
    if not cmd:
        raise ValueError("an agent command is required for independent write verification")
    policy = parent.get("write_retry_policy") or {}
    max_attempts = int(policy.get("retries", DEFAULTS["retries"])) + 1
    harness_attempts = int(
        policy.get("harness_retries", DEFAULTS["harness_retries"])) + 1
    base = policy.get("retry_backoff", DEFAULTS["retry_backoff"])
    cap = policy.get("retry_backoff_max", DEFAULTS["retry_backoff_max"])
    attempts = list(previous.get("attempts") or [])
    auxiliary["last_error"] = previous.get("last_error")
    # The class of the previous attempt is part of the receipt so a retry in a
    # LATER invocation keeps the correct wording too (the in-memory dict is
    # enough only within one process).
    auxiliary["last_failure_kind"] = previous.get("last_failure_kind")
    if session.exists() or session.is_symlink():
        session.rename(unique_path(session.with_name(f"{session.name}_previous")))
    attempt = 0
    kind_counts = {"content": 0, "harness": 0}
    run_id = auxiliary["id"]
    label = f"r{auxiliary['round']}" if auxiliary["round"] else "write"
    while True:
        attempt += 1
        number = len(attempts) + 1
        session.mkdir(parents=True)
        metadata = {"attempt": number}
        # The class of THIS attempt's failure decides how the NEXT attempt's
        # prompt describes it (`PROCESS_FAILURE_KINDS`). It is a local, assigned
        # to `auxiliary` only when the attempt fails: resetting it before
        # `prior_failure_block` runs would overwrite the PREVIOUS attempt's
        # class and every retry would be described as a process failure again --
        # the exact defect this records the class for.
        failure_kind = "harness"
        print(f"  [{label}] starting {run_id} ({stage})"
              + (f" [retry {attempt - 1}]" if attempt > 1 else ""), flush=True)
        try:
            guard = prepare(session)
            # The synthetic write-chain record carries no attempts_log; hand
            # the retry depth to prior_failure_block explicitly so a retry whose
            # own predecessor failed too escalates like every other stage.
            auxiliary["retry_failures"] = len(attempts)
            note = prior_failure_block(auxiliary, session) if auxiliary["last_error"] else ""
            write_text_atomic(session / PROMPT_FILE, note + "\n\n" + prompt if note else prompt)
            auxiliary["sandbox"] = str(session)
            result = run_with_provider_wait(
                lambda: _execute_attempt_raw(
                    session, auxiliary, _write_fresh_command(cmd), timeout),
                auxiliary)
            metadata.update(command=auxiliary.get("agent_command"),
                            prompt_sha256=auxiliary.get("prompt_sha256"),
                            duration=result.get("dur"), log=result.get("log"))
            if result.get("error") or result.get("rc") != 0:
                raise ValueError(result.get("error") or f"agent rc={result.get('rc')}")
            try:
                checked = check(session, guard)
            except (OSError, ValueError, TypeError):
                # The session ran; what refused it is the artifact, so the retry
                # must be told to FIX it, not that the failure may be transient.
                failure_kind = "content"
                raise
            write_json_atomic(session / "_pipeline_done.json",
                              {"run_id": auxiliary["id"], "stage": stage,
                               "status": "complete", "round": auxiliary["round"]})
            output_digest = _write_digest(session)
        except (OSError, ValueError, TypeError) as exc:
            auxiliary["last_failure_kind"] = failure_kind
            auxiliary["last_error"] = redact_secrets(str(exc))
            # A credential/auth refusal is deterministic (Rule 13): record the
            # failed attempt, but DO NOT spend a retry or schedule another one.
            non_retryable = agent_error_is_non_retryable(auxiliary["last_error"])
            if non_retryable:
                auxiliary["last_error"] = (
                    "non-retryable credential/auth error -- no retry can change it, "
                    "so the retry budget was not spent: " + auxiliary["last_error"])
                used, limit = len(attempts) + 1, len(attempts) + 1
            else:
                # Charge THIS failed attempt by the class of the error it
                # raised; calling the budget before the attempt pre-charged the
                # previous error (or None) and allowed one extra harness
                # attempt (F11).
                _kind, used, limit = retry_attempt_budget(
                    kind_counts, auxiliary["last_error"], max_attempts, harness_attempts)
            archived = unique_path(session.with_name(f"{session.name}_try{number}_failed"))
            session.rename(archived)
            metadata.update(error=auxiliary["last_error"], sandbox=archived.name)
            if metadata.get("log"):
                metadata["log"] = str(archived / Path(metadata["log"]).name)
            attempts.append(metadata)
            write_json_atomic(archived / "attempt.json", metadata)
            failed = {**previous, "id": auxiliary["id"],
                      "status": "failed", "attempts": attempts,
                      "last_error": auxiliary["last_error"],
                      "last_failure_kind": auxiliary["last_failure_kind"]}
            failed[_WRITE_RECEIPT_MAC] = _write_receipt_mac(failed, session)
            write_json_atomic(receipt, failed)
            detail = f"[{stage}] {run_id}: {auxiliary['last_error']}"
            print_failure(run_id, [auxiliary["last_error"]], note=stage)
            if non_retryable:
                recover_stage_incident(
                    "RETRY_EXHAUSTED", run_id, detail,
                    action="fix the credentials and reset the role; no retry can change this failure",
                    effect="the parent artifact stays frozen until the independent check passes",
                    attempt=used, max_attempts=limit, outcome="exhausted",
                )
                role = "read-only auditor" if stage != "write-repair" else stage
                raise ValueError(
                    f"{role} ({stage}) failed with a non-retryable credential/auth error "
                    f"(the retry budget was not spent): {exc}") from exc
            exhausted = used >= limit
            recover_stage_incident(
                "RETRY_EXHAUSTED" if exhausted else "RETRY_ATTEMPT", run_id, detail,
                action=("preserve the attempt for an independent retry" if exhausted else
                        "retry this role on fresh copies of the same inputs"),
                effect="the parent artifact stays frozen until the independent check passes",
                attempt=used, max_attempts=limit,
                outcome="exhausted" if exhausted else "retried",
            )
            if exhausted:
                role = "read-only auditor" if stage != "write-repair" else stage
                raise ValueError(f"{role} ({stage}) exhausted {used} attempt(s): {exc}") from exc
            wait_backoff(backoff_delay(base, attempt, cap), cap, stage, [auxiliary["id"]])
            continue
        attempts.append({**metadata, "sandbox": session.name})
        metadata = {"id": auxiliary["id"], **metadata, "attempts": attempts}
        saved = {**previous, "id": auxiliary["id"], "status": "done",
                 "attempts": attempts, "checked": checked,
                 "metadata": metadata, "output_digest": output_digest}
        saved[_WRITE_RECEIPT_MAC] = _write_receipt_mac(saved, session)
        write_json_atomic(receipt, saved)
        findings = ""
        if (stage == "write-repair" and isinstance(checked, tuple)
                and len(checked) == 2 and all(_log_count(count) is not None for count in checked)):
            confirmed, rejected = checked
            findings = (f"  findings: repair rows {confirmed + rejected} "
                        f"(confirmed {confirmed}, rejected {rejected})")
        elif (isinstance(checked, tuple) and len(checked) == 2
              and all(isinstance(items, list) for items in checked)):
            rows, blocked = checked
            row_type = "repair" if stage == "write-audit" else "residual"
            findings = f"  findings: {row_type} rows {len(rows)}, blocked {len(blocked)}"
        print(f"  [ok]   {run_id} done ({fmt_dur(metadata.get('duration'))})"
              + findings, flush=True)
        return checked, metadata


def _write_inputs(sb: Path, session: Path, output_rel: str) -> None:
    inputs = session / "inputs"
    inputs.mkdir()
    for entry in sorted(sb.iterdir()):
        if entry.name in (WRITE_QUALITY_DIR, output_rel) or entry.name.startswith("_"):
            continue
        if entry.is_dir():
            _write_input_digest(entry)
            shutil.copytree(entry, inputs / entry.name)
        elif entry.is_file():
            shutil.copy2(entry, inputs / entry.name)


def _author_tokens_in_root(sb: Path) -> list:
    """The root's tolerated author markers ([] = strict/refuse mode).

    Read from `pipeline_config.json`, not from the agent-writable sandbox: the
    audit must accept exactly what the operator recorded at setup/run.
    """
    return author_tokens_at(sb)


def _verification_bookkeeping_row(row) -> bool:
    """A writer-generated report/scratch row is outside post-repair verification.

    Repair rewrites CHANGELOG/REWRITE_REPORT/MANUAL_STEPS/README-AUTHOR-TO-COMPLETE/
    VISUAL_CHECK and work/*; the deterministic repair ledger check already bound
    those edits to the confirmed plan. Re-auditing the same mutable report prose
    in the verification session produced fresh rows every pass and made the
    write chain non-convergent (F02).
    """
    return (isinstance(row, dict)
            and isinstance(row.get("file"), str)
            and _repair_bookkeeping_rel(row["file"]))


def _verification_blocked_items(residual, extra=None) -> list:
    """Structured blocked/author-work rows for an unresolved verification pass."""
    out, seen = [], set()
    for item in list(residual or []) + (list(extra) if isinstance(extra, list) else []):
        try:
            norm = _normalize_blocked_item(item)
        except ValueError:
            # Reporting must not hide an already-recorded malformed dict (the
            # legacy B-01-only advisory shape); ingestion has already rejected
            # invalid audit artifacts.
            if isinstance(item, dict) and item:
                norm = item
            else:
                continue
        key = _blocked_item_identity(norm)
        if key not in seen:
            seen.add(key)
            out.append(norm)
    return out


def _write_audit(sb: Path, parent: dict, artifact: Path, cmd: list, timeout: int,
                 session: Path, stage: str, *, selected=None,
                 author_tokens=None) -> tuple:
    def prepare(attempt_dir):
        _write_copy(artifact, attempt_dir / "artifact")
        _write_inputs(sb, attempt_dir, WRITE_ARTIFACTS.get(parent["kind"], REVISED_DIR))
        make_tree_readonly(attempt_dir / "artifact")
        make_tree_readonly(attempt_dir / "inputs")
        return _quality_input_digest(attempt_dir)

    def check(attempt_dir, before):
        current = _quality_input_digest(attempt_dir)
        if before != current:
            raise ValueError("independent auditor changed its read-only artifact or inputs")
        audit = attempt_dir / "AUDIT.json"
        rows = _write_plan(audit, attempt_dir / "artifact")
        blocked = _normalize_blocked_list(
            _write_read_json(audit).get("blocked", []))
        return rows, blocked

    _verification_scope = ""
    _row_contract = ("Every confirmed repairable defect must have one row; no silently "
                     "omitted defects. ")
    if stage == "write-verification":
        _verification_scope = (
            "VERIFICATION SCOPE: the writer-generated report and scratch bookkeeping "
            "files (REWRITE_REPORT.md, VISUAL_CHECK.md, MANUAL_STEPS.md, "
            "README-AUTHOR-TO-COMPLETE.md, CHANGELOG.md, revision reports and work/*) "
            "were already checked by the bounded repair's deterministic ledger and are "
            "NOT re-audited here; never file a row against them. ")
        _row_contract = ("Report a row only for a confirmed unresolved defect in the "
                         "repaired manuscript/package payload; no silently omitted "
                         "manuscript defects. ")
    if parent["kind"] in CANDIDATE_PRODUCER_KINDS:
        _author_work_rule = (
            "A pre-existing author decision, missing external evidence or unrepairable "
            "scientific defect is author work, not a defect of this writer's artifact: "
            "record it in blocked with `type: \"carried_author_note\"` so it is carried "
            "as an author advisory rather than blocking the writer; never require the "
            "writer to fix it. A missing problems-surfaced recording is still a "
            "repairable row. Never manufacture a correction. ")
    elif parent["kind"] == "champion_audit":
        _author_work_rule = (
            "Author-work blockers (a pre-existing author decision, missing external "
            "evidence, unrepairable scientific work, artwork, raw-data regeneration, "
            "licensing or statistics) are advisory for the champion audit: record them "
            "in blocked with their location and prerequisite; tag a pre-existing "
            "author note that is not a defect of this artifact with `type`: "
            "\"carried_author_note\". They do not by themselves fail the champion or "
            "withhold a repaired champion; a confirmed repairable defect still needs a "
            "row. Never manufacture a correction. ")
    else:
        _author_work_rule = (
            "Record missing evidence, author decisions or unverifiable scientific repairs in "
            "blocked with their location and prerequisite; tag a pre-existing author note "
            "that is not a defect of this writer's artifact with `type`: "
            "\"carried_author_note\" so it is carried as an author advisory instead of "
            "blocking the writer; never manufacture a correction. ")
    prompt = (
        "INDEPENDENT WRITE AUDITOR — a NEW read/report-only session.\n"
        f"Original writer role: {parent['kind']}. Stage: {stage}.\n"
        + _write_mandate(parent["kind"], parent) + "\n"
        "Read all of artifact/ and the relevant original mandate/evidence under inputs/. "
        "Neither directory may change. Write only AUDIT.json and optional AUDIT.md. "
        + _verification_scope
        + _row_contract
        + "Use {\"rows\": [], \"blocked\": []} for a checked artifact needing no repairs. "
        "Each nonempty row has string fields id, file (relative to artifact/), location, "
        "wrong, correct, basis, edit, evidence. One row edits exactly ONE file (`file`). "
        "When a correction also requires updating existing companion bookkeeping files "
        "(for example CHANGELOG.md or REWRITE_REPORT.md), list those artifact-relative "
        "paths in an optional string list `companion_files` on that row; never hide an "
        "edit to another file inside the free-text `edit` field. A quoted correction in "
        "a companion file should instead have its own row. Quote the localized wrong/correct text "
        "where possible; an insertion has wrong=\"\", a deletion has correct=\"\". "
        "A row is a VISIBLE-TEXT correction: wrong must be text that actually occurs in "
        "the artifact and correct its replacement. Quote the artifact's own visible text "
        "exactly; NEVER quote OOXML/XML markup (a DOCX quote is the paragraph text a "
        "reader sees). A formatting-only change (table column widths or geometry, "
        "spacing, styling, page layout, fonts) leaves the visible text identical and "
        "cannot be authorized by a text quote: the pipeline's deterministic format "
        "fixer owns it after this audit. Do not plan one as a row; put it in blocked "
        "only when it needs a human, with the action and prerequisite. "
        + _author_work_rule
        + "Do not edit the artifact, inputs, parent sandbox or any published files. "
        "This is verification, not a writing or repair session.\n"
        + ("\n" + author_placeholder_rule(author_tokens) + "\n"
           if normalize_author_tokens(author_tokens) else ""))
    if "author_instructions_prompt_block" in globals():
        _ab = author_instructions_prompt_block(sb)
        if _ab:
            prompt = inject_author_instruction_block(prompt, _ab)
    (rows, blocked), metadata = _write_session(session, parent, cmd, timeout,
                                              prompt, stage, prepare, check, selected=selected)
    metadata["blocked"] = blocked
    return rows, metadata


def _write_created_text(text) -> str:
    """A created file's exact content, allowing ONE final line ending.

    A new file has no preimage a quote can bind to, so its bytes must equal the
    confirmed row's full `after` content. Only the writer's one trailing
    newline is optional; any other whitespace difference is unplanned content
    (F015).
    """
    text = str(text or "")
    if text.endswith("\r\n"):
        return text[:-2]
    if text.endswith("\n"):
        return text[:-1]
    return text


#: Raw OOXML/markup a repair ledger must never quote. The quotes bind to the
#: artifact's VISIBLE text (a DOCX quote is the extracted paragraph text); an
#: XML fragment can never match it, so accepting one only produced the opaque
#: "changed text outside its confirmed quotes" retry (2026-12-14).
_WRITE_QUOTE_MARKUP_RE = re.compile(
    r"</?(?:w|a|r|m|wp|wps|wpg|pic|v|o|x|mc):[A-Za-z]")


def _write_quote_is_markup(text) -> bool:
    return bool(_WRITE_QUOTE_MARKUP_RE.search(str(text or "")))


def _write_repair_check(pre: Path, after: Path, rows: list, ledger_path: Path, *,
                        with_counts: bool = False) -> tuple | None:
    data = _write_read_json(ledger_path)
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValueError("repair ledger must have a rows list")
    plan = {r["id"]: r for r in rows}
    ledger = {}
    for item in data["rows"]:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str)
                or not item["id"].strip() or item["id"] not in plan
                or item["id"] in ledger):
            raise ValueError("unknown, duplicate or malformed repair ledger row")
        if item.get("verdict") not in ("confirmed", "rejected"):
            raise ValueError("every repair requires a revalidation verdict and evidence")
        # "Re-runnable evidence", not merely a non-empty cell: `reason: "x"`
        # discharged a repair with no evidence at all.
        if not _defect_basis_ok(item.get("reason")):
            raise ValueError("every repair requires a revalidation verdict and "
                             "re-runnable evidence (a one-word reason is not evidence)")
        if item["verdict"] == "confirmed" and any(not isinstance(item.get(k), str)
                                                   for k in ("before", "after")):
            raise ValueError("confirmed repairs require exact before/after quotes")
        ledger[item["id"]] = item
    if set(ledger) != set(plan):
        raise ValueError("repair did not revalidate every planned item")
    confirmed = [r for r in rows if ledger[r["id"]]["verdict"] == "confirmed"]
    old, new = _write_manifest(pre), _write_manifest(after)
    try:
        _token_doc = revision_token_for_dir(after)
        _pkg_token = (str(_token_doc.get("token") or "")
                      if isinstance(_token_doc, dict) else "")
    except Exception:                                             # noqa: BLE001
        _pkg_token = ""
    # A version-token re-application is bookkeeping, not an unplanned edit: pair
    # a post path with its token-less preimage (the same document) before the
    # changed-file inventory is compared. (F14) Only a ONE-TO-ONE identity
    # (exactly one old and one new path) is a token rename: an identity that
    # gained or lost a path while carrying more than one path is ambiguous (an
    # added duplicate token copy or a stale token copy surviving beside the new
    # path) and fails closed, mirroring p08's `_revised_repair_violations`.
    old_by_identity, new_by_identity = {}, {}
    for rel in sorted(old):
        old_by_identity.setdefault(_repair_identity_rel(rel), []).append(rel)
    for rel in sorted(new):
        new_by_identity.setdefault(_repair_identity_rel(rel), []).append(rel)
    ambiguous = set()
    for _key in set(old_by_identity) | set(new_by_identity):
        _olds = set(old_by_identity.get(_key) or [])
        _news = set(new_by_identity.get(_key) or [])
        if _olds != _news and (len(_olds) > 1 or len(_news) > 1):
            ambiguous.add(_key)
    pre_for_post = {}
    _used_pre = set()
    for rel in sorted(new):
        if rel in old:
            continue
        _key = _repair_identity_rel(rel)
        _olds = old_by_identity.get(_key) or []
        _news = new_by_identity.get(_key) or []
        if (len(_olds) == 1 and len(_news) == 1
                and _repair_token_move_ok(_olds[0], rel, _pkg_token)):
            pre_for_post[rel] = _olds[0]
            _used_pre.add(_olds[0])

    def _post_rel(plan_rel: str) -> str:
        if plan_rel in new:
            return plan_rel
        cands = [post for post, pre in pre_for_post.items() if pre == plan_rel]
        return cands[0] if len(cands) == 1 else plan_rel

    def _group_for(post_rel: str) -> list:
        return [r for r in confirmed if _post_rel(r["file"]) == post_rel]

    def _row_companion_rels(row) -> set:
        """Confirmed-row bookkeeping companion paths (explicit or named in edit).

        A row may list existing bookkeeping files in `companion_files`; a legacy
        plan row whose free-text `edit` names an existing bookkeeping artifact
        file is accepted the same way (the archived F05 failure). Only
        bookkeeping-named files from the artifact tree are authorized.
        """
        own = _post_rel(row["file"])
        bookkeeping = {rel for rel in new
                       if _repair_bookkeeping_rel(rel)}
        out = set()
        listed = row.get("companion_files")
        if isinstance(listed, list):
            for comp in listed:
                if isinstance(comp, str):
                    rc = _post_rel(comp)
                    if rc in bookkeeping and rc != own:
                        out.add(rc)
        edit = str(row.get("edit") or "")
        if edit:
            for rel in bookkeeping:
                if rel == own:
                    continue
                base = Path(rel).name
                for token in (rel, base):
                    if re.search(r"(?<![A-Za-z0-9_./-])" + re.escape(token)
                                 + r"(?![A-Za-z0-9_./-])", edit):
                        out.add(rel)
                        break
        return out

    allowed = {_post_rel(r["file"]) for r in confirmed}
    # Bookkeeping files authorized as COMpanions by a confirmed row, tracked
    # per (row, target): a companion file may also carry confirmed rows of its
    # own (REWRITE_REPORT.md has AUD-033..038 while AUD-042 mandates updating
    # its counts), so the companion exemption must not stop at `not group`
    # (F05/R02).
    _companion_by_target: dict = {}
    for _r in confirmed:
        for _crel in _row_companion_rels(_r):
            _companion_by_target.setdefault(_crel, set()).add(_r["id"])
    allowed |= set(_companion_by_target)
    changed = set()
    for rel in new:
        if _repair_identity_rel(rel) in ambiguous:
            changed.add(rel)
            continue
        pre_rel = pre_for_post.get(rel, rel)
        if old.get(pre_rel) != new.get(rel):
            changed.add(rel)
    for rel in old:
        if rel not in new and rel not in _used_pre:
            changed.add(rel)
    # Derived renders of a confirmed editable source are bookkeeping: a repair
    # that fixes a `.tex` caption legitimately rebuilds the compiled PDF, and
    # that rebuild used to be reported as an unplanned file. (F06)
    _render_families, _confirmed_tex_families = set(), set()
    for r in confirmed:
        _src = _post_rel(r["file"])
        if Path(_src).suffix.lower() not in (".tex", ".ltx", ".docx", ".doc"):
            continue
        _fam = _repair_stem_family(_src)
        if not _fam:
            continue
        _render_families.add(_fam)
        if Path(_src).suffix.lower() in (".tex", ".ltx"):
            _confirmed_tex_families.add(_fam)
    if _confirmed_tex_families:
        _render_families |= _repair_tex_include_families(
            after, set(new), _confirmed_tex_families)
    derived = {rel for rel in new
               if Path(rel).suffix.lower() == ".pdf"
               and _repair_stem_family(rel) in _render_families
               and rel not in allowed}
    # Stage scratch under work/ at any depth is not a manuscript edit: the
    # shared `_repair_bookkeeping_rel` predicate treats a re-rendered derived
    # view (work/render/*, work/diffs/*) as freely changeable, and revision
    # repair accepts it; the write-repair check must agree (F05).
    _work_scratch = {rel for rel in changed
                     if any(part in CORPUS_EXCLUDE_TOP
                            for part in str(rel).split("/")[:-1])}
    unplanned = changed - allowed - derived - _work_scratch
    if unplanned:
        raise ValueError("bounded repair changed unplanned files: " + ", ".join(sorted(unplanned)))
    for rel in sorted(allowed):
        group = _group_for(rel)
        pre_rel = pre_for_post.get(rel, rel)
        if not group:
            # A confirmed row's companion bookkeeping file: it has no row of
            # its own (no per-row quotes), but creation/deletion is still not
            # authorized by a companion reference (F05).
            if rel not in new or pre_rel not in old:
                raise ValueError(
                    "bounded repair may not create or remove a companion file without "
                    f"its own confirmed row: {rel}")
            continue
        if group and all(_repair_style_only_row(r) for r in group):
            if pre_rel not in old or rel not in new:
                raise ValueError(
                    "bounded repair removed or created a file for a style-only row")
            for r in group:
                if _repair_norm(r.get("wrong") or "") != _repair_norm(r.get("correct") or "") \
                        or not _repair_norm(r.get("wrong") or ""):
                    raise ValueError(
                        "a style-only row must quote identical visible text in "
                        "`wrong` and `correct`")
                _item = ledger[r["id"]]
                _bq, _aq = _repair_norm(_item.get("before") or ""), _repair_norm(_item.get("after") or "")
                _q = _repair_norm(r.get("wrong") or "")
                if not _bq or not _aq or _bq != _aq or (_q not in _bq and _bq not in _q):
                    raise ValueError("repair quotes do not describe their planned correction")
            _sp = _repair_style_only_problem(pre, after, rel, pre_rel=pre_rel, rows=group)
            if _sp:
                raise ValueError(
                    f"repair style-only change rejected: {rel}: {_sp}")
            continue
        if any(_repair_style_only_row(r) for r in group):
            raise ValueError(
                "a style-only row cannot share a file with a text row in one plan")
        if rel not in new and (rel in old or pre_rel in old):
            raise ValueError("bounded repair removed an artifact file")
        if pre_rel not in old:
            # A CREATED file has no preimage a quote can bind to, so the only
            # safe contract is the full exact content of one confirmed row;
            # otherwise the repair could add arbitrary unplanned bytes (F015).
            # Compare exact text (only ONE final line ending is optional), so
            # unplanned leading/trailing spaces or blank lines are refused.
            cur_text = _repair_file_text(after / rel)
            if len(group) != 1 or cur_text is None:
                raise ValueError("bounded repair may create a file only from one confirmed "
                                 "full-content row")
            if _write_created_text(cur_text) != _write_created_text(
                    ledger[group[0]["id"]]["after"]):
                raise ValueError("a newly created file's bytes are not the confirmed "
                                 "row's full `after` content")
        quotes = [(ledger[r["id"]]["before"], ledger[r["id"]]["after"]) for r in group]
        for r in group:
            for field in ("before", "after"):
                if _write_quote_is_markup(ledger[r["id"]][field]):
                    raise ValueError(
                        f"repair ledger row {r['id']} quotes raw OOXML/markup, not the "
                        f"artifact's visible text ({rel}); quote the exact visible paragraph "
                        f"text the repair changed")
        if rel in _companion_by_target or _repair_bookkeeping_rel(rel):
            # Bookkeeping files (including the writer's own report/changelog
            # with its own confirmed rows) carry the documented FILE-LEVEL
            # bound: changes they mandate are not quotable here. Validate the
            # file's OWN confirmed rows separately (each must still be applied
            # and quote-consistent) instead of requiring every changed byte to
            # lie in an own-row quote. Creation/removal above remains refused
            # for companions.
            pairs = [(_repair_text_norm(rel, r["wrong"]),
                      _repair_text_norm(rel, r["correct"]), r.get("location"))
                     for r in group if r.get("wrong") and r.get("correct")]
            if pairs and _repair_plan_pairs_cover(pre, after, rel, pairs, pre_rel=pre_rel):
                raise ValueError(
                    f"repair did not apply the described wrong/correct changes: {rel}")
            pre_text = _repair_file_text(pre / pre_rel)
            cur_text = _repair_file_text(after / rel)
            if pre_text is not None and cur_text is not None:
                pre_n = _repair_text_norm(rel, pre_text)
                cur_n = _repair_text_norm(rel, cur_text)
                for r in group:
                    _w = str(r.get("wrong") or "")
                    _c = str(r.get("correct") or "")
                    _wn = _repair_text_norm(rel, _w) if _repair_norm(_w) else ""
                    _cn = _repair_text_norm(rel, _c) if _repair_norm(_c) else ""
                    if not _wn and _cn:
                        if (len(_repair_occurrences(cur_n, _cn))
                                <= len(_repair_occurrences(pre_n, _cn))):
                            raise ValueError(f"confirmed repair was not applied: {r['id']}")
                    elif _wn and not _cn:
                        if (len(_repair_occurrences(pre_n, _wn))
                                <= len(_repair_occurrences(cur_n, _wn))):
                            raise ValueError(f"confirmed repair was not applied: {r['id']}")
            for r in group:
                item = ledger[r["id"]]
                _before_q = _repair_norm(item.get("before") or "")
                _after_q = _repair_norm(item.get("after") or "")
                _plan_wrong = _repair_norm(r.get("wrong") or "")
                _plan_correct = _repair_norm(r.get("correct") or "")
                if _repair_plan_quote_problem(_before_q, _after_q,
                                              _plan_wrong, _plan_correct):
                    raise ValueError(
                        "repair quotes do not describe their planned correction")
                if old.get(pre_rel) == new.get(rel):
                    if _plan_wrong == _plan_correct:
                        raise ValueError(
                            f"confirmed repair row {r['id']} is a no-op: `correct` is "
                            f"identical to `wrong` and the file is byte-identical to the "
                            f"pre-repair copy")
                    raise ValueError(f"confirmed repair was not applied: {r['id']}")
            continue
        reason = _repair_spans_cover(pre, after, rel, quotes, pre_rel=pre_rel)
        if reason:
            # NAME the failed rule (and the side it failed on): the bare
            # "changed text outside its confirmed quotes" sent two operators and
            # one agent session looking for a quote error when the real cause was
            # an unquotable formatting change (2026-12-14).
            raise ValueError(
                f"repair changed text outside its confirmed quotes: {rel}: {reason}")
        # Match p08's caller: normalise the plan's wrong/correct text the same
        # way the file text is normalised, or a quote carrying double spaces /
        # line breaks never occurs in the normalised pre-text and a valid
        # repair is falsely rejected.
        pairs = [(_repair_text_norm(rel, r["wrong"]),
                  _repair_text_norm(rel, r["correct"]), r["location"])
                 for r in group if r["wrong"] and r["correct"]]
        if pairs and _repair_plan_pairs_cover(pre, after, rel, pairs, pre_rel=pre_rel):
            raise ValueError(f"repair did not apply the described wrong/correct changes: {rel}")
        pure_rows = [(r["wrong"], r["correct"], r.get("location")) for r in group]
        pure_problem = _repair_pure_rows_cover(pre, after, rel, pure_rows, pre_rel=pre_rel)
        if pure_problem:
            raise ValueError(f"repair changed text outside its plan: {rel}: {pure_problem}")
        for r in group:
            item = ledger[r["id"]]
            _before_q = _repair_norm(item.get("before") or "")
            _after_q = _repair_norm(item.get("after") or "")
            _plan_wrong = _repair_norm(r.get("wrong") or "")
            _plan_correct = _repair_norm(r.get("correct") or "")
            if _repair_plan_quote_problem(_before_q, _after_q,
                                          _plan_wrong, _plan_correct):
                raise ValueError("repair quotes do not describe their planned correction")
            if old.get(pre_rel) == new.get(rel):
                if _plan_wrong == _plan_correct:
                    raise ValueError(
                        f"confirmed repair row {r['id']} is a no-op: `correct` is "
                        f"identical to `wrong` and the file is byte-identical to the "
                        f"pre-repair copy")
                raise ValueError(f"confirmed repair was not applied: {r['id']}")
    return (len(confirmed), len(ledger) - len(confirmed)) if with_counts else None


def _archive_write_quality(sb: Path) -> None:
    quality = sb / WRITE_QUALITY_DIR
    if quality.is_dir() and not quality.is_symlink():
        history = safe_mkdir(sb / "_write_quality_history")
        quality.rename(unique_path(history / WRITE_QUALITY_DIR))


def _quality_legacy_venue_profile_candidates(sb: Path) -> list:
    """Profile JSON files at a legacy venue staging root.

    The add-venue prompt requires the agent to write `_pipeline_done.json` in
    the same root, so a bare `*.json` glob counted the completion marker as a
    second profile and skipped legacy normalization (F23). Bookkeeping JSON and
    hidden entries are not venue profiles.
    """
    return [p for p in sb.glob(f"*{VENUE_PROFILE_SUFFIX}")
            if not is_bookkeeping_name(p.name)
            and not p.name.startswith(("_", "."))]


def _quality_legacy_venue_artifact(sb: Path) -> Path:
    """Normalize the old top-level venue layout into the regular staged store."""
    store = sb / "store"
    if not store.exists():
        vid = sb.name
        candidates = _quality_legacy_venue_profile_candidates(sb)
        if len(candidates) != 1:
            raise ValueError(f"the legacy venue staging at {vid} needs one profile")
        vid = candidates[0].name[:-len(VENUE_PROFILE_SUFFIX)]
        safe_mkdir(store)
        for name in (candidates[0].name, "README.md", vid + VENUE_OFFICIAL_SUFFIX,
                     vid + VENUE_EXEMPLAR_SUFFIX):
            source = sb / name
            if source.is_symlink():
                raise ValueError(f"legacy venue staging contains a symlink: {source}")
            if source.is_dir():
                _write_copy(source, store / name)
            elif source.is_file():
                shutil.copy2(source, store / name)
    return store


def _quality_chain_inputs(sb: Path, artifact: Path) -> dict:
    # A chain is compared on the real writer inputs; root bookkeeping reports
    # created by a postcheck are not inputs (same rule as the sealed receipt).
    return _write_input_digests(sb, artifact.name)


def _register_quality_chain(sb: Path, rec: dict, quality: Path, chain: dict) -> None:
    write_json_atomic(quality / "CHAIN.json", chain)
    root = _enclosing_run_root(sb)
    if root is not None:
        index = safe_mkdir(root / "runs" / ".write-quality")
        for stage in WRITE_QUALITY_STAGES:
            rid = f"{rec['id']}_write-{stage}"
            if not _safe_state_segment(rid):
                raise ValueError(f"invalid writer quality run id: {rid!r}")
            upstream = {"audit": rec["id"], "repair": f"{rec['id']}_write-audit",
                        "verification": f"{rec['id']}_write-repair"}[stage]
            write_json_atomic(index / f"{rid}.json", {
                "writer": sb.resolve().relative_to(root).as_posix(), "deps": [upstream],
            })


def _write_quality_audit_pair_enabled(ctx, rec: dict) -> bool:
    """Does this writer audit run the report-only pre/post pair panel?

    Only the stages whose policy is `on-with-both-judged` keep a pre-repair
    snapshot. The writer's own recorded policy is authoritative when present;
    the root config is the fallback (a resumed attempt).
    """
    kind = str((rec or {}).get("kind") or "")
    if kind not in CANDIDATE_PRODUCER_KINDS and kind != "template-rewrite":
        return False
    raw = (rec or {}).get("write_audit")
    if raw is None and ctx is not None:
        key = WRITE_AUDIT_CONFIG_KEYS.get(kind)
        if key:
            try:
                raw = write_audit_policy(ctx, None, key)
            except Exception:                                     # noqa: BLE001
                raw = None
    return str(raw or "").strip().lower() in _WRITE_AUDIT_BOTH


def audit_write_output(sb: Path, rec: dict, cmd: list, timeout: int,
                       output_rel: str = None, verify_only: bool = False,
                       repair: bool = True, *, selected=None, ctx=None) -> dict:
    """Audit exact bytes, repair only a plan, independently verify, then publish.

    Nothing is installed into the parent artifact on any failure. Auxiliary
    attempts are separate sessions and their metadata never replaces the
    author's prompt/session identity. An interrupted chain has no passing
    digest and therefore cannot be adopted as an accepted output.

    ``repair=False`` remains available for callers that need a report-only
    audit: a non-empty plan then fails the attempt instead of opening a
    bounded-repair pass. Every registered write-stage writer uses the default
    repair-enabled gate; the response writer also runs its internal write-audit
    chain always on. That chain is advisory (it flags and repairs what it safely
    can, but an unresolved plan never fails the writer); the optional
    response-audit/response-repair chain re-audits the letter when enabled.

    A candidate producer (``rewrite``/``integrate``) is not the correction
    surface: author-level items its audit records are carried as advisory
    author work (``author_work_advisory``), not a failed candidate. Its own
    mandate rows still go through the bounded repair and fail when unresolved.
    The champion-audit chain uses the same advisory treatment for author-work
    blockers: the champion is the selected judged candidate and the bounded
    repair cannot perform author-only work, so those items are carried as
    advisory and do not withhold a repaired champion whose repairable rows pass
    verification. An unresolved repairable residual or a repair-introduced
    regression still withholds it.
    """
    output_rel = output_rel or WRITE_ARTIFACTS[rec["kind"]]
    artifact = sb / output_rel
    quality = sb / WRITE_QUALITY_DIR
    if output_rel == ".":
        # Legacy venue staging keeps its payload at the sandbox root. Keep
        # pipeline receipts outside the artifact inventory and staging copy.
        artifact = _quality_legacy_venue_artifact(sb)
        output_rel = artifact.name
    elif (rec.get("kind") == "add-venue" and output_rel == "store"
            and not (sb / "store").exists()):
        # The add-venue publisher supports the legacy root layout (a single
        # profile at the sandbox root, no store/); normalize it BEFORE the
        # automatic audit so the audit checks the bytes the publisher installs.
        # (F23)
        _legacy_profiles = [p for p in _quality_legacy_venue_profile_candidates(sb)
                            if p.is_file() and not p.is_symlink()]
        if len(_legacy_profiles) == 1:
            artifact = _quality_legacy_venue_artifact(sb)
            output_rel = artifact.name
    if ctx is None and "write_quality_ctx" in globals():
        ctx = write_quality_ctx(sb)
    if quality.is_symlink():
        raise ValueError("write quality directory is a symlink")
    if quality.exists() and not quality.is_dir():
        # A regular file at the bookkeeping path is not a directory (F014).
        quality.unlink()
    chain = {"id": rec["id"], "kind": rec["kind"], "round": rec.get("round", 0),
             "output": output_rel, "verify_only": verify_only, "repair": repair,
             "inputs": _quality_chain_inputs(sb, artifact)}
    existing = read_json(quality / "CHAIN.json", revive=False, lenient=True) or {}
    if not isinstance(existing, dict):
        raise ValueError(f"malformed quality chain record: {quality}")
    current_digest = _write_owned_digest(artifact)
    # Audit/recheck the CURRENT accepted bytes. The pre-repair copy under
    # `before/` is the writer's original input and is needed only when the
    # `repair` stage itself is retried; it is not the verification/recheck
    # snapshot (re-auditing used to feed the auditor stale pre-repair bytes).
    # (F13)
    original = artifact
    if (selected == "repair" and existing.get("accepted") == current_digest
            and (quality / "before").is_dir()):
        original = quality / "before"
    original_digest = _write_digest(original)
    chain["original"] = ((existing.get("original", original_digest)
                          if existing.get("accepted") == current_digest
                          and original == artifact else original_digest))
    if {k: existing.get(k) for k in chain} != chain:
        if selected is not None:
            raise DepsNotMet("the writer artifact or its inputs changed; audit the current writer attempt")
        _archive_write_quality(sb)
        quality.mkdir()
        _register_quality_chain(sb, rec, quality, chain)
    else:
        chain = existing
    result = {"status": "failed", "role": rec["kind"], "sessions": [], "repairs": 0}
    rec.pop("repair_regression", None)
    rec["write_quality"] = result
    try:
        # Protect all original inputs and the parent's completion marker too.
        protected = {p.name: _write_input_digest(p)
                     for p in sb.iterdir() if p.name not in (WRITE_QUALITY_DIR, "_write_quality_history")}

        def unchanged():
            current = {p.name: _write_input_digest(p)
                       for p in sb.iterdir() if p.name not in (WRITE_QUALITY_DIR, "_write_quality_history")}
            if protected != current:
                raise ValueError("quality session changed the original writer sandbox")

        rows, metadata = _write_audit(sb, rec, original, cmd, timeout,
                                      quality / "audit", "write-audit", selected=selected,
                                      author_tokens=_author_tokens_in_root(sb))
        blocked = metadata.get("blocked", [])
        _advisory_blocked = rec["kind"] in ADVISORY_AUTHOR_WORK_KINDS
        _carried_notes = [item for item in blocked
                          if _is_carried_author_note(item)]
        blocked = [item for item in blocked
                   if not _is_carried_author_note(item)]
        if _carried_notes:
            result["author_work_advisory"] = _verification_blocked_items(
                [], _carried_notes)
        if not verify_only and (
                not rows or selected == "audit" or not repair):
            if not rows:
                _why = "audit plan is empty (0 repairable rows)"
                _nonrep = len(blocked or []) + len(_carried_notes or [])
                if _nonrep:
                    _why += f"; {_nonrep} blocked/author-work item(s) recorded"
            elif selected == "audit":
                _why = (f"audit plan has {len(rows)} repairable row(s), but only the "
                        f"audit stage was selected in this invocation")
            else:
                _why = (f"audit plan has {len(rows)} repairable row(s), but bounded "
                        f"repair is disabled for this audit call")
            announce_no_bounded_repair(rec, _why)
        if blocked and not rows:
            if _advisory_blocked:
                # A candidate producer or the champion-audit chain is not the
                # correction surface: the audit found no defect in its mandate.
                # Keep the author's open items (carried notes included) on the
                # record and accept it.
                result["author_work_advisory"] = _verification_blocked_items(
                    _carried_notes, blocked)
            else:
                # The audit COMPLETED; the remaining work needs the author. Keep the
                # list as structured data so the scheduler can stop without making
                # the retry decision from a 600-character error excerpt.
                result["blocked_author_work"] = _normalize_blocked_list(blocked)
                result.update(
                    status="blocked",
                    error="write audit reports blocked author work: "
                          + json.dumps(blocked, ensure_ascii=False))
                raise ValueError(result["error"])
        if selected == "audit":
            unchanged()
            return metadata
        result["sessions"].append(metadata)
        unchanged()
        if rows and verify_only:
            _bk_rows = [r for r in rows if _verification_bookkeeping_row(r)]
            if _bk_rows:
                result["verification_report_rows_ignored"] = len(_bk_rows)
                rows = [r for r in rows if not _verification_bookkeeping_row(r)]
        if rows and verify_only:
            # A verify_only pass is the final verification of an already-repaired
            # deliverable. An unresolved row is recorded as an author advisory on
            # the unchanged bytes instead of turning the writer into a terminal
            # blocked failure (F09): the caller withholds the modified candidate
            # and can decide on the pre-repair bytes.
            _items = _verification_blocked_items(
                _carried_notes, list(rows or []) + list(blocked or []))
            result["author_work_advisory"] = _items
            result["verification_residual_rows"] = rows
            result["withheld_candidate"] = True
            result["withheld_reason"] = (
                "post-repair verification still finds defects; the modified "
                "candidate is withheld and the pre-repair bytes are kept with an "
                "author advisory")
            result.update(
                status="done",
                artifact_digest=_write_owned_digest(artifact),
                audited_digest=original_digest,
                checked_at=utcnow())
        if rows and not verify_only and not repair:
            raise ValueError("the independent write audit found repairable defects; this "
                             "writer's single bounded-repair chain owns the repair -- the "
                             "author must fix them first")
        if rows and not verify_only:
            repair = quality / "repair"

            def prepare_repair(attempt_dir):
                _write_copy(original, attempt_dir / "artifact")
                _write_inputs(sb, attempt_dir, output_rel)
                make_tree_readonly(attempt_dir / "inputs")
                plan = attempt_dir / "PLAN.json"
                write_json_atomic(plan, {"rows": rows})
                os.chmod(plan, stat.S_IMODE(plan.stat().st_mode) & ~0o222)
                return _write_digest(attempt_dir / "inputs"), sha256_file(plan)

            def check_repair(attempt_dir, guard):
                current = (_write_digest(attempt_dir / "inputs"),
                           sha256_file(attempt_dir / "PLAN.json"))
                if guard != current:
                    raise ValueError("bounded repair modified its immutable inputs/plan")
                unchanged()
                return _write_repair_check(original, attempt_dir / "artifact", rows,
                                           attempt_dir / "LEDGER.json", with_counts=True)

            prompt = (
                write_pre_verification_block("write-repair") + "\n"
                + "BOUNDED WRITE REPAIR — one separate session, never a new authoring pass.\n"
                + _write_mandate(rec["kind"], rec) + "\n"
                "Read PLAN.json, artifact/ and inputs/. Re-open locations and independently "
                "reverify EVERY row using its evidence. Edit ONLY artifact/ and ONLY files "
                "named by confirmed rows' `file` fields (plus any existing bookkeeping "
                "`companion_files` those rows list). Write LEDGER.json outside artifact/ with {\"rows\": [{\"id\": "
                "\"...\", \"verdict\": \"confirmed|rejected\", \"reason\": \"re-runnable evidence\", "
                "\"before\": \"exact applied quote\", \"after\": \"exact applied quote\"}]}. "
                "Include adjacent unchanged context in before/after quotes for insertions "
                "and deletions so the entire changed span, including separators, is covered. "
                "When the artifact is a DOCX, before/after are the VISIBLE paragraph text "
                "(what a reader sees), never OOXML/XML tags. A planned change that leaves "
                "the visible text identical -- column widths, table geometry, spacing, "
                "styling -- cannot be confirmed under this contract: REJECT that row with "
                "evidence saying it is formatting-only, and do not edit the artifact for it. "
                "Account for each id exactly once. Reject unverifiable corrections with evidence; "
                "do not invent a replacement. If a confirmed row edits a TeX/Word source whose "
                "derived PDF must be rebuilt, rebuilding that PDF is allowed; never edit inputs/, "
                "PLAN.json, parent files or any other unplanned item. Do not conduct another "
                "review or repair loop.\n"
                + write_post_self_audit_block("write-repair") + "\n"
                + ("\n" + author_placeholder_rule(_author_tokens_in_root(sb)) + "\n"
                   if _author_tokens_in_root(sb) else ""))
            if "author_instructions_prompt_block" in globals():
                _ab = author_instructions_prompt_block(sb)
                if _ab:
                    prompt = inject_author_instruction_block(prompt, _ab)
            _, repair_metadata = _write_session(
                repair, rec, cmd, timeout, prompt, "write-repair", prepare_repair, check_repair,
                selected=selected,
            )
            _repair_ledger = read_json(repair / "LEDGER.json",
                                       revive=False, lenient=True) or {}
            if isinstance(_repair_ledger, dict):
                result["repairs"] = sum(
                    1 for _item in (_repair_ledger.get("rows") or [])
                    if isinstance(_item, dict)
                    and _item.get("verdict") == "confirmed")
            if selected == "repair":
                return repair_metadata
            result["sessions"].append(repair_metadata)
            _repair_regressions = []
            rec.pop("repair_regression", None)
            _evidence_ctx = ctx
            if _evidence_ctx is None:
                _evidence_ctx = type("_QualityGateCtx", (), {})()
                _evidence_ctx.cfg = {}
                _evidence_ctx.state = {}
                _evidence_ctx.root = sb
                _evidence_ctx.pristine = sb
                _evidence_ctx.runs_dir = sb / "runs"
                _evidence_ctx.reports_dir = sb / "reports"
            if original.is_dir() and (repair / "artifact").is_dir():
                try:
                    _ev_before = code_side_evidence(_evidence_ctx, original,
                                                    f"{rec['id']}:before")
                    _ev_after = code_side_evidence(_evidence_ctx, repair / "artifact",
                                                   f"{rec['id']}:after")
                    _delta = stage_evidence_delta(
                        _ev_before, _ev_after,
                        rec.get("format_fix_rules_introduced"))
                    _repair_regressions = repair_regression_problems(_delta)
                    rec["repair_regression"] = _repair_regressions
                    result["repair_evidence_delta"] = _delta
                    result["repair_lengths"] = {
                        "before": (_ev_before.get("lengths") or {}).get("rows"),
                        "after": (_ev_after.get("lengths") or {}).get("rows"),
                        "over_cap_words": _delta.get("over_cap_words"),
                    }
                except Exception as _re:                          # noqa: BLE001
                    result["repair_regression_check_error"] = (
                        f"{type(_re).__name__}: {_re}")
                    _repair_regressions = [
                        f"the repair-regression gate could not run: {type(_re).__name__}: {_re}"]
                    rec["repair_regression"] = list(_repair_regressions)
            if _repair_regressions:
                _reg_items = [{
                    "id": "REPAIR-REGRESSION",
                    "file": output_rel,
                    "issue": ("the bounded repair introduced a mechanical regression: "
                              + "; ".join(_repair_regressions)),
                    "basis": "code-side pre/post evidence delta",
                }]
                _withheld_items = _verification_blocked_items(
                    _reg_items, list(blocked or []) + list(_carried_notes or []))
                result["author_work_advisory"] = _withheld_items
                result["repair_regression"] = list(_repair_regressions)
                result["withheld_candidate"] = True
                result["withheld_reason"] = (
                    "the bounded repair introduced a mechanical regression; the "
                    "repaired candidate is withheld and the pre-repair bytes are "
                    "kept with an author advisory")
                result["sessions"].append({
                    "id": "write-verification-skipped",
                    "stage": "write-verification",
                    "status": "skipped",
                    "reason": "repair-introduced mechanical regression; candidate withheld",
                })
                residual = []
                metadata = {}
                _verify_blocked = []
                _all_blocked = []
            else:
                residual, metadata = _write_audit(sb, rec, repair / "artifact", cmd, timeout,
                                                  quality / "verification", "write-verification",
                                                  selected=selected,
                                                  author_tokens=_author_tokens_in_root(sb))
            unchanged()
            _verify_blocked = metadata.get("blocked", []) if isinstance(metadata, dict) else []
            if isinstance(_verify_blocked, list):
                _verify_blocked = list(_verify_blocked)
            else:
                _verify_blocked = []
            _carried_v = [item for item in _verify_blocked
                          if _is_carried_author_note(item)]
            _verify_blocked = [item for item in _verify_blocked
                               if not _is_carried_author_note(item)]
            if _carried_v:
                _carried_notes.extend(_carried_v)
                result["author_work_advisory"] = _verification_blocked_items(
                    [], _carried_notes)
            # F02: verification is scoped to the manuscript/package payload; a fresh
            # row against writer-generated report bookkeeping is not a residual
            # defect of the writer's artifact (the repair ledger already bound it).
            _report_rows = [r for r in (residual or [])
                            if _verification_bookkeeping_row(r)]
            if _report_rows:
                result["verification_report_rows_ignored"] = len(_report_rows)
            residual = [r for r in (residual or [])
                        if not _verification_bookkeeping_row(r)]
            _all_blocked = list(blocked or []) + list(_verify_blocked or [])
            if not _repair_regressions:
                result["sessions"].append(metadata)
            # Any unresolved verification defect of the repaired candidate is
            # withheld instead of failing the writer terminally: the intact
            # pre-repair bytes remain the writer's accepted output and the
            # unresolved items are surfaced as an author advisory. This makes a
            # repair-introduced residual (e.g. an over-cap word count) decide on
            # the pre-repair candidate rather than blocking author work (F01/F02).
            _withheld = bool(_repair_regressions)
            # A repair-regression withholding already carries the merged
            # REPAIR-REGRESSION + blocked/carried advisory and the mechanical
            # regression reason; the residual/verification/blocked branches
            # below must not overwrite them (R01).
            if not _repair_regressions:
                if residual:
                    _withheld = True
                    result["author_work_advisory"] = _verification_blocked_items(
                        _carried_notes, list(residual) + list(_all_blocked))
                    result["withheld_candidate"] = True
                    result["withheld_reason"] = (
                        "post-repair verification found unresolved defects; the "
                        "repaired candidate is withheld and the pre-repair bytes are "
                        "kept with an author advisory")
                elif _verify_blocked and not _advisory_blocked:
                    _withheld = True
                    result["author_work_advisory"] = _verification_blocked_items(
                        _carried_notes, _all_blocked)
                    result["withheld_candidate"] = True
                    result["withheld_reason"] = (
                        "post-repair verification reports blocked author work; the "
                        "repaired candidate is withheld and the pre-repair bytes are "
                        "kept with an author advisory")
                elif _advisory_blocked:
                    # A candidate producer's or the champion-audit chain's author-level
                    # gaps are carried for the author, not a failed candidate. The
                    # verification audit re-derives the list for the repaired artifact,
                    # so prefer it when it ran, and combine with the initial audit's
                    # list so a later pass that only repeats some items loses none.
                    _advisory = _verification_blocked_items(
                        _carried_notes, list(blocked or []) + list(_verify_blocked or []))
                    if _advisory:
                        result["author_work_advisory"] = _advisory
                elif blocked:
                    _withheld = True
                    result["author_work_advisory"] = _verification_blocked_items(
                        _carried_notes, blocked)
                    result["withheld_candidate"] = True
                    result["withheld_reason"] = (
                        "repairable items were bounded repaired, but author work "
                        "remains; the repaired candidate is withheld and the "
                        "pre-repair bytes are kept with an author advisory")
                elif _carried_notes:
                    result["author_work_advisory"] = _verification_blocked_items(
                        _carried_notes, [])
            # Install only the independently verified, bounded result. A
            # withheld candidate leaves the pre-repair artifact in place.
            candidate = repair / "artifact"
            _pair_snapshot = None
            if not _withheld and _write_owned_digest(candidate) != current_digest:
                if _write_quality_audit_pair_enabled(ctx, rec):
                    # Preserve the exact pre-repair bytes for the separate
                    # report-only pair panel. The snapshot is bookkeeping: it
                    # lives under write_quality/ and never enters the corpus.
                    _pair_snapshot = quality / "prerepair"
                    if _pair_snapshot.exists() or _pair_snapshot.is_symlink():
                        rmtree_force(_pair_snapshot, ignore_errors=True)
                    _write_copy(original, _pair_snapshot)
                incoming = unique_path(quality / "installation")
                _write_copy(candidate, incoming)
                # If this is a second accepted repair, preserve both the
                # original writer attempt and the prior installed result.
                backup = unique_path(quality / "before")
                artifact.rename(backup)
                try:
                    incoming.rename(artifact)
                except BaseException:
                    backup.rename(artifact)
                    raise
        elif selected is not None and selected != "verification":
            raise DepsNotMet(f"the audit has no repairable plan for {selected}")
        result.update(status="done", artifact_digest=_write_owned_digest(artifact),
                      input_digests=_write_input_digests(sb, output_rel),
                      audited_digest=original_digest, checked_at=utcnow())
        if (locals().get("_pair_snapshot") is not None
                and not result.get("withheld_candidate")):
            try:
                result["audit_prerepair"] = {
                    "snapshot": _pair_snapshot.relative_to(sb).as_posix(),
                    "digest": _write_digest(_pair_snapshot),
                    "recorded_at": utcnow(),
                }
            except (OSError, ValueError) as exc:
                result["audit_prerepair_error"] = f"{type(exc).__name__}: {exc}"
    except (OSError, ValueError, TypeError) as exc:
        result["error"] = str(exc)
    if selected is not None and result.get("status") != "done":
        raise ValueError(str(result.get("error") or "the selected quality stage failed"))
    # RESULT.json lives in the agent-writable sandbox: authenticate it with the
    # process-local key, exactly like the per-stage receipts, so a hand-run
    # session cannot mint a `done` record and skip the independent audit (F110).
    result[_WRITE_RECEIPT_MAC] = _write_receipt_mac(result, sb)
    write_json_atomic(quality / "RESULT.json", result)
    if result["status"] == "blocked":
        # A terminal blocked/manual outcome (unresolved post-repair defects or
        # author work): recorded as structured data for the scheduler, never a
        # retryable writer failure (F01).
        return result
    if result["status"] != "done":
        raise ValueError("mandatory independent write audit failed: " + result["error"])
    chain["accepted"] = result["artifact_digest"]
    write_json_atomic(quality / "CHAIN.json", chain)
    (quality / "RECHECK").unlink(missing_ok=True)
    return result


def write_quality_problem(sb: Path, kind: str, rec: dict = None, output: str = None) -> str:
    """Require a passing audit of the exact current artifact, not a stale flag."""
    try:
        record = (rec.get("write_quality") or {}) if rec is not None else _write_read_json(
            sb / WRITE_QUALITY_DIR / "RESULT.json")
        if rec is None and not _write_receipt_authentic(record, sb):
            # Shape is not provenance: a forged RESULT.json with the matching
            # digest and empty input_digests was accepted from the manual
            # conform sandbox and skipped the mandatory independent audit
            # (F110). Only a receipt this process's auditor wrote is trusted.
            return ("mandatory independent write audit is missing/invalid: "
                    "RESULT.json is not an authenticated audit receipt")
        if (sb / WRITE_QUALITY_DIR / "RECHECK").exists():
            return "independent write quality has a pending check"
        if record.get("status") != "done" or record.get("role") != kind:
            return "mandatory independent write audit is incomplete"
        output = output or WRITE_ARTIFACTS.get(kind, REVISED_DIR)
        if record.get("artifact_digest") != _write_owned_digest(sb / output):
            return "mandatory independent write audit is stale: artifact bytes changed"
        inputs = record.get("input_digests")
        if not isinstance(inputs, dict):
            return "mandatory independent write audit has no input provenance"
        current_names = _write_input_names(sb, output)
        # Records from before the bookkeeping filter may still name a root
        # report (FORMAT_FIX/CODE_SCANS/PKG2) that a postcheck created. Filter
        # the stored names by the SAME predicate as the current inventory so a
        # bookkeeping-only delta does not look like a writer-input change.
        stored_names = {name for name in inputs
                        if name not in (WRITE_QUALITY_DIR, output)
                        and not name.startswith("_")
                        and not is_bookkeeping_name(name)
                        and not is_non_shippable_name(name)
                        and not _is_aux_doc(name)}
        if stored_names != current_names:
            return "mandatory independent write audit is stale: writer inputs changed"
        for name in sorted(stored_names):
            if _unsafe_package_rel(name) or "/" in name or "\\" in name:
                return "invalid independent write audit input path"
            if inputs.get(name) != _write_input_digest(sb / name):
                return "mandatory independent write audit is stale: writer inputs changed"
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return "mandatory independent write audit is missing/invalid: " + str(exc)
    return ""


def write_quality_artifact_digest(sb: Path, rec: dict):
    """Current owned digest of a writer's artifact before its postcheck, or None."""
    kind = str((rec or {}).get("kind") or "")
    if kind not in WRITE_ARTIFACTS:
        return None
    record = rec.get("write_quality")
    if (not isinstance(record, dict) or record.get("status") != "done"
            or str(record.get("role") or "") != kind):
        return None
    output = str(WRITE_ARTIFACTS.get(kind) or "")
    if not output or output == ".":
        return None
    artifact = sb / output
    if not artifact.is_dir() or artifact.is_symlink():
        return None
    try:
        return _write_owned_digest(artifact)
    except (OSError, ValueError, TypeError):
        return None


def postcheck_reseal_baseline(ctx, rec: dict):
    """The writer artifact digest captured before the postcheck handler runs.

    None when this run kind has no audited writer receipt. The entry digest is
    what lets the re-seal keep an out-of-band artifact edit stale while still
    accepting the pipeline's own deterministic postcheck transformations.
    """
    if str((rec or {}).get("kind") or "") not in WRITE_ARTIFACTS:
        return None
    try:
        sb = Path(ctx.sandbox_of(rec))
    except (AttributeError, TypeError, OSError):
        return None
    return write_quality_artifact_digest(sb, rec)


def reseal_write_quality_after_postcheck(ctx, rec: dict, before_digest: str = None) -> str:
    """Re-seal the audited writer receipt after the deterministic postcheck.

    The independent audit certifies the writer's authored output. The writer
    postcheck then runs pipeline-owned transformations (format normalization,
    generation-token rename, evidence backfill, the non-shippable sweep and its
    own reports). They are not writer edits, so the receipt is re-sealed against
    the final package bytes while preserving the audit-time digest. A changed
    real writer input, a missing/extra input, a pending RECHECK, an artifact
    that already differed when the postcheck started (a change outside the
    pipeline's transformations), or an unauthenticated receipt is never
    re-sealed; that leaves the stale gate to reject it at decision time.

    `before_digest` is the artifact digest captured before the postcheck
    handler ran. When it differs from the receipt's audited digest, the
    artifact changed before the deterministic transformations could have made
    it, so the reseal is refused. Callers that invoke this after their own
    deterministic changes pass no value.

    Returns "" on success/no-op, else a human-readable refusal reason.
    """
    kind = str((rec or {}).get("kind") or "")
    if kind not in WRITE_ARTIFACTS:
        return ""
    try:
        sb = Path(ctx.sandbox_of(rec))
    except (AttributeError, TypeError, OSError):
        return ""
    quality = sb / WRITE_QUALITY_DIR
    if (quality / "RECHECK").exists():
        return ""
    record = rec.get("write_quality")
    if (not isinstance(record, dict) or record.get("status") != "done"
            or str(record.get("role") or "") != kind):
        return ""
    if not _write_receipt_authentic(record, sb):
        return "postcheck reseal refused: the audit receipt is not authentic"
    if (before_digest is not None
            and str(before_digest) != str(record.get("artifact_digest") or "")):
        return ("postcheck reseal refused: the writer artifact changed before "
                "the postcheck")
    chain = None
    try:
        chain = _write_read_json(quality / "CHAIN.json")
    except (OSError, ValueError):
        chain = None
    # The expected output is the run kind's artifact, never the agent-writable
    # CHAIN.json field: a planted path must not choose what gets hashed/signed.
    output = str(WRITE_ARTIFACTS.get(kind) or "")
    if not output or output == ".":
        return ""
    artifact = sb / output
    if not artifact.is_dir() or artifact.is_symlink():
        return ""
    old_inputs = record.get("input_digests")
    if not isinstance(old_inputs, dict):
        return "postcheck reseal refused: the audit receipt has no input provenance"
    old_kept = {name: digest for name, digest in old_inputs.items()
                if name not in (WRITE_QUALITY_DIR, output)
                and not name.startswith("_")
                and not is_bookkeeping_name(name)
                and not is_non_shippable_name(name)
                and not _is_aux_doc(name)}
    try:
        current_inputs = _write_input_digests(sb, output)
    except (OSError, ValueError, TypeError) as exc:
        return f"postcheck reseal refused: writer inputs are unreadable ({exc})"
    for name, digest in old_kept.items():
        if name not in current_inputs:
            return f"postcheck changed writer inputs: {name} disappeared"
        if current_inputs[name] != digest:
            return f"postcheck changed writer inputs: {name}"
    added = sorted(set(current_inputs) - set(old_kept))
    if added:
        return "postcheck added writer input(s): " + ", ".join(added[:5])
    try:
        new_artifact = _write_owned_digest(artifact)
    except (OSError, ValueError, TypeError) as exc:
        return f"postcheck reseal refused: artifact is unreadable ({exc})"
    old_artifact = str(record.get("artifact_digest") or "")
    if new_artifact == old_artifact and set(old_inputs) == set(current_inputs):
        return ""
    if "audit_artifact_digest" not in record:
        record["audit_artifact_digest"] = old_artifact
    record["artifact_digest"] = new_artifact
    record["input_digests"] = current_inputs
    record["postcheck_resealed_at"] = utcnow()
    _ff = rec.get("format_fix") if isinstance(rec.get("format_fix"), dict) else {}
    _bf = rec.get("backfill") if isinstance(rec.get("backfill"), dict) else {}
    _tok = rec.get("revision_token") if isinstance(rec.get("revision_token"), dict) else {}
    record["postcheck_reseal"] = {
        "superseded_digest": old_artifact,
        "final_digest": new_artifact,
        "format_fix_changes": int(_ff.get("changes") or 0),
        "backfill_restored": len(_bf.get("restored") or []),
        "revision_token": str(_tok.get("token") or ""),
        "recorded_at": record["postcheck_resealed_at"],
    }
    record[_WRITE_RECEIPT_MAC] = _write_receipt_mac(record, sb)
    write_json_atomic(quality / "RESULT.json", record)
    if isinstance(chain, dict):
        chain["accepted"] = new_artifact
        chain["postcheck_resealed_at"] = record["postcheck_resealed_at"]
        write_json_atomic(quality / "CHAIN.json", chain)
    return ""


def postcheck_reseal_warnings(ctx, rec: dict, before_digest: str = None) -> list:
    """The postcheck's re-seal, as warning lines for the attempt record."""
    if str((rec or {}).get("kind") or "") not in WRITE_ARTIFACTS:
        return []
    try:
        problem = reseal_write_quality_after_postcheck(ctx, rec, before_digest)
    except Exception as exc:                                      # noqa: BLE001
        problem = ("the writer receipt could not be re-sealed after postcheck: "
                   f"{type(exc).__name__}: {exc}")
    return [problem] if problem else []


def _candidate_author_work_warnings(rec: dict) -> list:
    """Warning lines for author work a diversity candidate's audit recorded.

    REWRITE/INTEGRATE are diversity candidates, not the correction surface
    (Rule 2); their audit's pre-existing author-level items are advisory and
    never a failed candidate. Keep them visible in the attempt's warnings and
    point at the full structured list in write_quality/RESULT.json.
    """
    _wq = rec.get("write_quality")
    advisory = _wq.get("author_work_advisory") if isinstance(_wq, dict) else None
    if not (isinstance(advisory, list) and advisory):
        return []
    _warn_items = _verification_blocked_items([], advisory)
    ids = ", ".join(str(item.get("id") or item.get("issue") or "?")
                    for item in _warn_items[:6])
    more = f", +{len(advisory) - 6} more" if len(advisory) > 6 else ""
    return [
        f"the independent write audit carried {len(advisory)} pre-existing author-level "
        f"item(s) outside this diversity candidate's mandate (not a defect of this "
        f"candidate; the full list is in write_quality/RESULT.json): {ids}{more}"]


def _archived_quality_problem(ctx, rec: dict, data: dict, sb: Path) -> str:
    """Provenance check for an archived write-quality record after prune.

    Shape alone is not provenance: accept the record only when its MAC is
    authentic for this run root, or its artifact digest matches the digest the
    orchestrator recorded in `rec['write_quality_pruned']` when it archived it.
    """
    if not isinstance(data, dict):
        return "the archived write-quality record is not a JSON object"
    root = getattr(ctx, "root", None)
    anchor = Path(root) if isinstance(root, (str, Path)) and Path(root).is_dir() else sb
    try:
        authentic = _write_receipt_authentic(data, anchor)
    except Exception:                                             # noqa: BLE001
        authentic = False
    pruned = str(rec.get("write_quality_pruned") or "")
    bound = bool(pruned) and str(data.get("artifact_digest") or "") == pruned
    if not (authentic or bound):
        return ("the archived write-quality record is not authenticated and does not "
                "match the recorded pruned digest")
    return ""


def required_writer_problem(ctx, rec: dict) -> str:
    # The response writer's internal write-audit chain is always on and
    # advisory: its unresolved plan is flagged for the downstream
    # response-audit/response-repair chain, never a publication/certification
    # blocker by itself. The response-audit stage is the independent gate when
    # enabled (its own --response-audit off is the recorded opt-out).
    kind = rec.get("kind")
    if kind == "response":
        return ""
    sb = ctx.sandbox_of(rec)
    if kind == "revise":
        # The chain is three separate runs: the arm itself is accepted by its
        # own postcheck, and the repaired candidate carries its own
        # verification. Neither is this run's bookkeeping, so the arm has no
        # generic write_quality record to require here.
        if sb.exists():
            return ""
        # A pruned arm replays its archived record (see `prune`). It is a
        # quality RECORD, not a filename: an empty object or `status: failed`
        # used to pass as an audited arm.
        archived = ctx.reports_dir / "write_quality" / f"{rec['id']}.json"
        if not archived.is_file():
            return "missing revised artifact"
        data = read_json(archived, revive=False, lenient=True)
        if not isinstance(data, dict):
            return "the archived write-quality record is not a JSON object"
        if str(data.get("status") or "") != "done":
            return f"the archived write-quality record says status {data.get('status')!r}"
        if str(data.get("role") or "") not in ("", "revise"):
            return f"the archived write-quality record names role {data.get('role')!r}"
        if not str(data.get("artifact_digest") or ""):
            return "the archived write-quality record carries no artifact digest"
        _archived_problem = _archived_quality_problem(ctx, rec, data, sb)
        if _archived_problem:
            return _archived_problem
        return ""
    if kind in WRITE_ARTIFACTS:
        # Every other audited writer kind is validated from its exact-byte
        # write_quality receipt at the decision boundary, unless its audit was
        # explicitly recorded OFF (F14/F34). An explicit per-run policy wins
        # over the root config default.
        if rec.get("write_audit") is not None:
            if write_audit_off_value(rec.get("write_audit")):
                return ""
        else:
            try:
                configured = write_audit_policy(
                    ctx, None, WRITE_AUDIT_CONFIG_KEYS.get(kind))
            except Exception:                                     # noqa: BLE001
                configured = "off"
            if configured == "off":
                return ""
        if not sb.exists():
            archived = ctx.reports_dir / "write_quality" / f"{rec['id']}.json"
            if not archived.is_file():
                return "missing writer artifact"
            data = read_json(archived, revive=False, lenient=True)
            if not isinstance(data, dict):
                return "the archived write-quality record is not a JSON object"
            if str(data.get("status") or "") != "done":
                return f"the archived write-quality record says status {data.get('status')!r}"
            if str(data.get("role") or "") not in ("", kind):
                return f"the archived write-quality record names role {data.get('role')!r}"
            if not str(data.get("artifact_digest") or ""):
                return "the archived write-quality record carries no artifact digest"
            _archived_problem = _archived_quality_problem(ctx, rec, data, sb)
            if _archived_problem:
                return _archived_problem
            return ""
        return write_quality_problem(sb, kind, rec)
    return ""


def _find_quality_selection(ctx: Ctx, run_id: str):
    if not _safe_state_segment(run_id) or "_write-" not in run_id:
        return None
    parent_id, stage = run_id.rsplit("_write-", 1)
    if stage not in WRITE_QUALITY_STAGES:
        return None
    entry = read_json(ctx.runs_dir / ".write-quality" / f"{run_id}.json",
                      revive=False, lenient=True)
    if not isinstance(entry, dict) or not entry.get("writer"):
        return None
    sb = contained_under(ctx.root, entry["writer"])
    quality = sb / WRITE_QUALITY_DIR
    _refuse_symlinked_read_parent(quality / "CHAIN.json")
    chain = _write_read_json(quality / "CHAIN.json")
    outputs = {**WRITE_ARTIFACTS, "revise": REVISED_DIR}
    if not isinstance(chain, dict):
        raise ValueError(f"the quality record for {run_id} has invalid writer metadata")
    _missing = [k for k in ("id", "kind", "output", "round", "verify_only", "repair")
                if k not in chain]
    if _missing:
        # A partial agent-authored CHAIN.json crashed with a bare KeyError in
        # `_run_selected_quality` (F19); report it as invalid metadata instead.
        raise ValueError(f"the quality record for {run_id} is incomplete (missing "
                         f"{', '.join(_missing)})")
    if (chain.get("id") != parent_id or chain.get("kind") not in outputs
            or chain.get("output") != outputs[chain["kind"]]):
        raise ValueError(f"the quality record for {run_id} has invalid writer metadata")
    session = quality / stage
    if not _quality_stage_receipt(session).is_file():
        return None
    return sb, chain, stage


def quality_status_lines(ctx: Ctx) -> list:
    index = ctx.runs_dir / ".write-quality"
    if not index.is_dir() or index.is_symlink():
        return []
    lines = []
    for path in sorted(index.glob("*.json")):
        try:
            selection = _find_quality_selection(ctx, path.stem)
            if selection is None:
                continue
            sb, _chain, stage = selection
            entry = _write_read_json(_quality_stage_receipt(sb / WRITE_QUALITY_DIR / stage))
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        lines.append(f"  {path.stem}: {entry.get('status', 'unknown')} "
                     f"({len(entry.get('attempts') or [])} attempt(s))")
    return lines


def _reset_quality_selection(quality: Path, stage: str) -> None:
    write_text_atomic(quality / "RECHECK", stage + "\n")
    for downstream in WRITE_QUALITY_STAGES[WRITE_QUALITY_STAGES.index(stage):]:
        path = _quality_stage_receipt(quality / downstream)
        record = read_json(path, revive=False, lenient=True)
        if isinstance(record, dict):
            record["status"] = "pending"
            write_json_atomic(path, record)


def _resume_writer_quality(ctx: Ctx, rec: dict, cmd, timeout: int) -> bool:
    """Finish an explicitly retried quality chain against the same writer bytes."""
    sb = ctx.sandbox_of(rec)
    quality = sb / WRITE_QUALITY_DIR
    if not (quality / "RECHECK").is_file():
        return False
    try:
        chain = _write_read_json(quality / "CHAIN.json")
    except (OSError, ValueError) as exc:
        # JSONDecodeError is a ValueError; a malformed agent-written CHAIN.json
        # must be the documented code-3 refusal, not a traceback (F142).
        die(f"{rec['id']}: write_quality/CHAIN.json does not parse as a JSON object "
            f"({exc}); the quality chain cannot be resumed", code=3)
    if not isinstance(chain, dict):
        die(f"{rec['id']}: write_quality/CHAIN.json does not parse as a JSON object; "
            f"the quality chain cannot be resumed", code=3)
    _missing = [k for k in ("output", "verify_only", "repair") if k not in chain]
    if _missing:
        # A partial agent-authored CHAIN.json crashed with a bare KeyError (F134).
        die(f"{rec['id']}: write_quality/CHAIN.json is incomplete (missing "
            f"{', '.join(_missing)}); the quality chain cannot be resumed", code=3)
    try:
        _wq_out = audit_write_output(sb, rec, cmd, timeout, output_rel=chain["output"],
                                     verify_only=chain["verify_only"],
                                     repair=chain["repair"], ctx=ctx)
        if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
            raise ValueError(str(_wq_out.get("error") or "blocked author work"))
    except (OSError, ValueError, TypeError) as exc:
        die(f"{rec['id']}: cannot resume independent write quality: {exc}", code=3)
    return True


def _run_selected_quality(ctx: Ctx, args, selection) -> None:
    sb, chain, stage = selection
    quality = sb / WRITE_QUALITY_DIR
    current = read_text_bounded(quality / "RECHECK")
    receipt = _quality_stage_receipt(quality / stage)
    try:
        recorded = _write_read_json(receipt)
    except (OSError, ValueError) as exc:
        die(f"{chain.get('id') or 'write-quality'}: the {stage} quality receipt is "
            f"malformed ({exc}); re-run the writer stage instead of resuming it",
            code=3)
    if not isinstance(recorded, dict) or not recorded.get("id"):
        # `recorded['id']` raised KeyError for an id-less receipt (F75).
        die(f"{chain.get('id') or 'write-quality'}: the {stage} quality receipt "
            f"carries no run id; re-run the writer stage instead of resuming it",
            code=3)
    if recorded.get("status") == "done" or not current:
        _reset_quality_selection(quality, stage)
    if args.manual and not args.agent_cmd:
        die("an independent write-quality check needs an agent command", code=2)
    for key in ("retries", "retry_backoff", "retry_backoff_max"):
        if getattr(args, key, DEFAULTS[key]) < 0:
            die(f"--{key.replace('_', '-')} must be non-negative", code=2)
    if args.timeout is not None and args.timeout < 0:
        die("--timeout must be non-negative", code=2)
    cmd = _agent_cmd_override(args.agent_cmd)
    if cmd is None:
        harness, model = _agent_pair_from_options(args.agent_harness, args.agent_model)
        cmd = resolve_agent_model_cmd(harness, model, None)
    parent = {"id": chain["id"], "kind": chain["kind"], "round": chain["round"],
              "write_retry_policy": write_retry_policy_from(args)}
    try:
        _wq_out = audit_write_output(
            sb, parent, cmd, _timeout_seconds(args, DEFAULTS["timeout"]),
            output_rel=chain["output"], verify_only=chain["verify_only"],
            repair=chain["repair"], selected=stage, ctx=ctx)
        if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
            raise ValueError(str(_wq_out.get("error") or "blocked author work"))
    except (OSError, ValueError, TypeError, DepsNotMet) as exc:
        die(f"{recorded.get('id') or 'write-quality'}: {exc}", code=3)
    print(f"[run] {recorded.get('id') or 'write-quality'}: independent {stage} passed; run the owning workflow "
          "to accept the checked output")


def ensure_conform_quality(sb: Path, args, verify_only: bool = False, command=None) -> None:
    if write_audit_policy(sb, args, "template_audit") == "off":
        print("[conform] WARNING: the template writer's audit/repair is OFF "
              "(--conform-audit off); the conformed output is accepted unaudited")
        return
    problem = write_quality_problem(sb, "template-rewrite")
    quality = sb / WRITE_QUALITY_DIR
    chain = read_json(quality / "CHAIN.json", revive=False, lenient=True) or {}
    if not isinstance(chain, dict):
        # CHAIN.json lives in the agent-writable sandbox: a malformed list must
        # fail the stage with a clear message, not an AttributeError traceback.
        die("write_quality/CHAIN.json does not parse as a JSON object; the conform "
            "quality chain cannot be read", code=3)
    if chain.get("kind") == "template-rewrite" and (quality / "RECHECK").is_file():
        verify_only = bool(chain.get("verify_only", verify_only))
    if not problem:
        return
    agent = str(getattr(args, "agent", None) or DEFAULTS.get("agent", "codex"))
    # `run --manual` stages the writer session for the operator: without an
    # independent auditor command there is nothing that may audit the bytes, so
    # adoption is blocked (an explicit --agent-cmd is that auditor).
    manual = agent == "manual" or bool(getattr(args, "manual", False))
    if not command and manual and not getattr(args, "agent_cmd", None):
        die("conform adoption blocked: " + problem +
            "; rerun conform with --agent/--agent-cmd for independent verification")
    rec = {"id": TEMPLATE_REWRITE_DIRNAME, "kind": "template-rewrite", "round": 0}
    rec["write_retry_policy"] = write_retry_policy_from(args)
    try:
        _wq_out = audit_write_output(
            sb, rec, command or resolve_agent_cmd(agent, getattr(args, "agent_cmd", None)),
            _timeout_seconds(args, DEFAULTS.get("timeout", 6 * 3600)),
            verify_only=verify_only)
        if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
            raise ValueError(str(_wq_out.get("error") or "blocked author work"))
    except (OSError, ValueError, TypeError) as exc:
        die("conform adoption blocked: " + str(exc))


# One executor boundary covers automatic and resumed authoring sessions. A
# named auxiliary prompt is a bounded repair/read-only role, never a writer.


def _write_fresh_command(cmd: list) -> list:
    """A continuation of the author is never an independent auditor session."""
    fresh = list(cmd)
    if len(fresh) > 3 and fresh[1:3] == ["exec", "resume"]:
        del fresh[2:4]
    for flag in ("--session-id", "--resume"):
        while flag in fresh:
            at = fresh.index(flag)
            del fresh[at:at + 2]
    fresh = [arg for arg in fresh if arg != "--continue"]
    return fresh


def _execute_attempt_in(sb: Path, rec: dict, cmd: list, timeout: int,
                        prompt_name: str = PROMPT_FILE, log_name: str = "_agent.log",
                        archive_marker: bool = True, attempt: int = None,
                        early_stop=None, ctx=None) -> dict:
    author = (rec.get("kind") in WRITE_ARTIFACTS
              and prompt_name in (PROMPT_FILE, RESUME_PROMPT_FILE)
              and not write_audit_off_value(rec.get("write_audit")))
    if author:
        rec.pop("write_quality", None)
        rec.pop("blocked_author_work", None)
        rec.pop("write_audit_advisory", None)
        rec.pop("repair_regression", None)
        previous = sb / WRITE_QUALITY_DIR
        if previous.is_symlink() or (previous.exists() and not previous.is_dir()):
            # The sandbox is agent-writable: a regular file named
            # write_quality made shutil.rmtree raise NotADirectoryError and
            # crash the retry (F014). A non-directory is stale junk; unlink it.
            previous.unlink()
        elif previous.exists():
            _archive_write_quality(sb)
    result = run_with_provider_wait(
        lambda: _execute_attempt_raw(sb, rec, cmd, timeout, prompt_name, log_name,
                                     archive_marker, attempt=attempt,
                                     early_stop=early_stop),
        rec)
    if author and result.get("rc") == 0 and not result.get("error"):
        try:
            # Every audited writer gets the same audit -> one bounded repair ->
            # independent verification gate. The response writer's internal
            # write-audit chain is always on and ADVISORY. It still audits and
            # repairs as much as it safely can, but an unresolved plan or a
            # failed repair is only flagged, never a failed writer attempt; the
            # optional response-audit/response-repair chain re-audits the letter
            # when enabled.
            _advisory = rec.get("kind") == "response"
            if _advisory:
                try:
                    _wq_out = audit_write_output(sb, rec, cmd, timeout, repair=True,
                                                 ctx=ctx)
                    if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
                        raise ValueError(str(_wq_out.get("error") or "blocked author work"))
                    if isinstance(_wq_out, dict) and _wq_out.get("withheld_candidate"):
                        _adv = (_wq_out.get("author_work_advisory")
                                if isinstance(_wq_out.get("author_work_advisory"), list)
                                else [])
                        _info = {
                            "status": "withheld",
                            "withheld_reason": str(_wq_out.get("withheld_reason")
                                                   or "repaired candidate withheld")[:600],
                            "author_work_advisory": _adv,
                        }
                        rec["write_audit_advisory"] = dict(_info)
                        result["write_audit_advisory"] = _info
                        if _adv:
                            result["author_work_advisory"] = list(_adv)
                    else:
                        result["write_audit_advisory"] = {"status": "clean-or-repaired"}
                except (OSError, ValueError, TypeError) as exc:
                    rec["write_audit_advisory"] = {
                        "status": "flagged", "error": str(exc)[:600]}
                    result["write_audit_advisory"] = dict(rec["write_audit_advisory"])
                    print("[response] WARNING: the internal write-audit chain flagged an "
                          "issue; the response-audit stage can re-audit and repair it: "
                          + str(exc)[:400])
            else:
                _wq_out = audit_write_output(sb, rec, cmd, timeout, repair=True,
                                             ctx=ctx)
                if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
                    raise ValueError("mandatory independent write audit: "
                                     + str(_wq_out.get("error") or "blocked author work"))
                _author_work = (rec.get("write_quality") or {}).get(
                    "author_work_advisory")
                if isinstance(_author_work, list) and _author_work:
                    result["author_work_advisory"] = list(_author_work)
        except (OSError, ValueError, TypeError) as exc:
            result.update(rc=1, error=str(exc), failure_kind="write_quality")
            _blocked = (rec.get("write_quality") or {}).get("blocked_author_work")
            if isinstance(_blocked, list) and _blocked:
                result["blocked_author_work"] = list(_blocked)
    return result


def ensure_decision_write_quality(ctx) -> None:
    """Certification cannot replay skipped, failed or stale authoring audits."""
    # Certification/adoption never treats an old skipped audit as a pass.
    missing_write_quality = []
    for run in ctx.runs():
        if run.get("status") == "done" and (
                run.get("kind") in ("revise", "response")
                or run.get("kind") in WRITE_ARTIFACTS):
            problem = required_writer_problem(ctx, run)
            if problem:
                missing_write_quality.append(f"{run['id']}: {problem}")
    if missing_write_quality:
        die("decision blocked by mandatory post-write quality checks: "
            + "; ".join(missing_write_quality[:8]), code=5)


def conform_templates_for_source(ctx, source: Path) -> dict:
    """Use Word templates for Word submissions; preserve other source formats."""
    if any(p.suffix.lower() == ".docx" and not is_non_manuscript_rel(
            p.relative_to(source).as_posix()) for p in template_package_files(source)):
        return venue_word_templates(ctx)
    return {}


def conform_document_names(source: Path) -> list:
    return [p.relative_to(source).as_posix() for p in template_package_files(source)
            if p.suffix.lower() in (".docx", ".md", ".txt", ".tex", ".ltx", ".rst")
            and not is_non_manuscript_rel(p.relative_to(source).as_posix())]


def guideline_conform_postcheck(sb: Path, source: Path, policy=None) -> dict:
    """Guideline conformance for non-Word packages, with explicit content parity.

    Layout/preamble changes are declared in the existing replacement ledger;
    the independent conform auditor verifies the actual venue rules and meaning.
    Read-only evidence, analysis code, figures and other non-prose files remain
    byte-identical. Original file names and the complete package are preserved.
    """
    out = sb / "out"
    errors, warnings = [], []
    checked = covered = 0
    before, after = Counter(), Counter()
    documents = []
    ledger = out / "REPLACEMENT_LEDGER.md"
    exceptions, ledger_errors = _template_ledger_exceptions(ledger)
    if not ledger.is_file():
        errors.append("out/REPLACEMENT_LEDGER.md is missing")
    errors.extend(ledger_errors)
    source_files = template_package_files(source)
    names = {p.relative_to(source).as_posix() for p in source_files}
    text_exts = {".md", ".txt", ".tex", ".ltx", ".rst"}
    for original in source_files:
        rel = original.relative_to(source).as_posix()
        if rel == "REPLACEMENT_LEDGER.md":
            continue  # this stage must write its own replacement ledger
        target = out / rel
        if target.is_symlink() or not target.is_file():
            errors.append(f"{rel}: source package file is missing from conformed output")
            continue
        prose = (original.suffix.lower() in text_exts and not is_non_manuscript_rel(rel)
                 and not is_bookkeeping_name(original.name)
                 and not original.name.lower().startswith("readme"))
        if not prose:
            if sha256_file(original) != sha256_file(target):
                errors.append(f"{rel}: conformance changed protected/non-prose source bytes")
            continue
        documents.append(rel)
        for path, counter in ((original, before), (target, after)):
            text = read_text_bounded(path)
            if text is None:
                errors.append(f"{rel}: cannot read document for content parity")
                continue
            counter.update(_template_norm_para(p) for p in re.split(r"\n\s*\n", text)
                           if p.strip())
    if not documents:
        errors.append("no editable manuscript text was available for guideline conformance")
    expected = before.copy()
    for row in exceptions:
        if row["kind"] in ("rewrap", "drop"):
            if not expected[row["source"]]:
                errors.append("replacement ledger source does not name an available paragraph")
            else:
                expected[row["source"]] -= 1
        if row["kind"] in ("rewrap", "addition"):
            expected[row["output"]] += 1
    expected += Counter()  # remove exhausted zero-count source paragraphs
    if expected != after:
        errors.append("conformed text differs from source without exact replacement-ledger accounting")
    allowed_extras = {"REPLACEMENT_LEDGER.md", "VISUAL_CHECK.md"}
    for target in template_package_files(out):
        rel = target.relative_to(out).as_posix()
        if rel not in names and rel not in allowed_extras:
            errors.append(f"{rel}: conformance added an undeclared package file")
    checked = sum(before.values())
    covered = sum((before & after).values())
    return {"ok": not errors, "errors": errors, "warnings": warnings,
            "documents": documents, "template_prose_left": [],
            "coverage": {"checked": checked, "covered": covered,
                         "ratio": covered / checked if checked else 0},
            "mode": "source-format-guidelines"}


def conform_context(ctx, source: Path) -> dict:
    """Bind a conformer's acceptance to its source and destination rules.

    `source` is the bookkeeping-filtered package file map under the CURRENT
    bookkeeping predicate, and the predicate version is recorded so a later
    classification fix can migrate an existing context instead of invalidating
    a completed stage (F44).
    """
    files = {p.relative_to(source).as_posix(): sha256_file(p)
             for p in template_package_files(source)}
    templates = {}
    if venue_templates_enabled():
        official = official_template_files(venue_id_of(ctx), ctx.root,
                                          manuscript_names=article_type_manuscript_names(ctx))
        for role in ("word", "latex"):
            for key, value in (official.get(role) or {}).items():
                for path in (value if isinstance(value, list) else [value]):
                    if isinstance(path, Path) and path.is_file():
                        templates[f"{role}/{key}/{path.name}"] = sha256_file(path)
    return {"source": files, "venue": venue_profile_of(ctx).to_dict(),
            "journal": journal_of(ctx), "policy": format_policy_of(ctx),
            "templates": templates,
            "bookkeeping_rule_version": BOOKKEEPING_RULE_VERSION}


def _conform_context_migration_only_bookkeeping(accepted, current, source: Path) -> bool:
    """True when `accepted` differs from `current` only by source entries that
    are NOW classified as bookkeeping and whose bytes are unchanged, or only by
    the bookkeeping-rule version field (an older context recorded before the
    version existed or under an earlier version).

    The old context hashed the bookkeeping classifier's then-current output; a
    later classifier fix that excludes a backup copy must not make the completed
    stage stale (F44). Any missing/changed substantive source entry or changed
    destination rule keeps the stage stale.
    """
    if not isinstance(accepted, dict) or not isinstance(current, dict):
        return False
    a_src, c_src = accepted.get("source"), current.get("source")
    if not isinstance(a_src, dict) or not isinstance(c_src, dict):
        return False
    for key in set(accepted) | set(current):
        if key in ("source", "bookkeeping_rule_version"):
            continue
        if accepted.get(key) != current.get(key):
            return False
    # The current predicate's substantive set must be present unchanged.
    for rel, digest in c_src.items():
        if a_src.get(rel) != digest:
            return False
    extras = set(a_src) - set(c_src)
    if not extras:
        # Source and destination rules are otherwise identical; the only
        # difference is the missing/legacy bookkeeping_rule_version field,
        # which require_conform_context migrates to the current value.
        return True
    for rel in extras:
        try:
            p = Path(rel)
            if p.is_absolute() or ".." in p.parts:
                return False
            if not is_bookkeeping_name(p.name):
                return False
            target = Path(source) / p
            if target.is_symlink() or not target.is_file():
                return False
            if sha256_file(target) != a_src.get(rel):
                return False
        except (OSError, TypeError, ValueError):
            return False
    return True


def require_conform_context(ctx, sb: Path, source: Path) -> None:
    try:
        accepted = _write_read_json(sb / "CONFORM_CONTEXT.json")
        current = conform_context(ctx, source)
        if accepted == current:
            return
        if _conform_context_migration_only_bookkeeping(accepted, current, source):
            # Persist the migrated context (best effort) so later invocations
            # do not repeat the comparison; failure to write (read-only root)
            # still accepts the equivalent context.
            try:
                write_json_atomic(sb / "CONFORM_CONTEXT.json", current)
            except (OSError, ValueError, TypeError):
                pass
            return
    except (OSError, ValueError, TypeError):
        pass
    die("conform stage is stale: its source or destination rules differ (or the legacy "
        "stage has no provenance). Rebuild the template-first stage with `conform --force "
        "--source " + str(source) + " --agent` (use `--agent manual` to fill the session "
        "by hand; a venue with no official Word template still requires `--agent`), then "
        "re-run; the prior out/ is archived under `_superseded/` before the rebuild.")


def journal_finalization_round(ctx) -> int:
    """A valid registered early stop is a completed journal workflow too."""
    configured = max(1, ctx.rounds_count())
    _stop_raw = ctx.state.get("stopped_early")
    stop = _stop_raw if isinstance(_stop_raw, dict) else {}
    after = int(stop.get("after_round") or 0)
    if (int(stop.get("planned_rounds") or 0) == configured and 0 < after < configured
            and all((ctx.round_get(r) or {}).get("status") == "done"
                    for r in range(1, after + 1))
            and not any((ctx.round_get(r) or {}).get("status") == "done"
                        for r in range(after + 1, configured + 1))):
        return after
    return configured
