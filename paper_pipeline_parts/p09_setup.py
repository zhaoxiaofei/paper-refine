# -*- coding: utf-8 -*-
# Part 09/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# =====================================================================
# SETUP
# =====================================================================

def _save_root_config(ctx: Ctx, event: str, *, detail: str) -> None:
    """Persist the configuration and its registry mirror under the caller's lock."""
    ctx.state["config"] = ctx.cfg
    write_json_atomic(ctx.cfg_path, ctx.cfg)
    ctx.log(event, detail=detail)
    ctx.save_state()


def _freeze_runtime_bundle(src: Path, root: Path) -> list:
    """Copy the validated runtime into a new root and preserve file modes."""
    try:
        copied = copy_asset_dirs(src, root)
        for name in PIPELINE_MODULE_FILES:
            _safe_restore_copy(src / name, root / name, root)
    except (OSError, RuntimeError) as exc:
        # `copy_asset_dirs` refuses a symlinked maintained-asset tree with a
        # RuntimeError (a predictable configuration error, not an I/O error):
        # catching only OSError sent it to main's UNEXPECTED_EXCEPTION path and
        # printed a traceback instead of this named setup refusal.
        die(f"cannot freeze the runtime into {root}: {exc}. "
            "Re-run setup with the same arguments after resolving the source tree "
            "or the copy error.")
    return copied


def _setup_round_arg(args, key: str):
    """The operator's per-round value, or the default only when the flag is ABSENT.

    An explicitly supplied empty string is a usage error, not "use the
    expensive default": `--judges ""` used to plan 2 judges because every
    consumer wrote `value or DEFAULTS[...]` (F151). The parser stores None for
    an absent flag, so only None falls back.
    """
    raw = getattr(args, key, None)
    return DEFAULTS[key] if raw is None else raw


#: The random per-root owner token a live setup writes beside its marker.
SETUP_OWNER = "_setup_owner"


def _write_setup_marker(root: Path, marker: Path) -> None:
    """Write the interrupted-setup marker with a fresh random owner token."""
    token = secrets.token_hex(16)
    owner = Path(root) / SETUP_OWNER
    try:
        # Atomic writes: a direct write_text that crashes mid-write left a
        # truncated owner/marker, and a crash between the two files left a root
        # the next setup refused as "not empty" (F24).
        write_text_atomic(owner, token + "\n")
        write_text_atomic(marker, f"setup started {utcnow()} token {token}\n")
    except OSError:
        # Do not leave a half marker that makes the root look non-empty while
        # failing the ownership check on the next setup.
        try:
            owner.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _interrupted_setup_marker(root: Path, marker: Path) -> bool:
    """True only for a root THIS pipeline's interrupted setup left behind.

    A bare file named `_setup_in_progress` used to authorise `rmtree_force` of
    any non-empty directory without state.json (F48). Require the exact payload
    setup writes (including the random owner token), the matching owner file
    setup writes beside it, AND a partial-root shape setup creates (`runs/`,
    `reports/`, `non-revised/` or `pipeline_config.json`). A stale/copied marker
    no longer authorises deletion; only a real interrupted setup (marker plus
    its own random owner record) does.
    """
    try:
        text = read_text_bounded(marker)
    except OSError:
        text = None
    try:
        owner = read_text_bounded(Path(root) / SETUP_OWNER)
    except OSError:
        return False
    if owner is None or not re.fullmatch(r"[0-9a-f]{32}", owner.strip()):
        return False
    if text is not None:
        match = re.match(r"^setup started .*? token ([0-9a-f]{32})\s*$", text.strip())
        if not match or not hmac.compare_digest(match.group(1), owner.strip()):
            return False
    # A crash between the two atomic writes (or before the marker's write
    # completed) leaves a valid owner with no marker. The random owner token
    # plus the partial-root shape below still prove this is an interrupted
    # setup, not any non-empty directory (F24).
    root = Path(root)
    return ((root / "pipeline_config.json").is_file()
            or any((root / name).is_dir()
                   for name in (*PRISTINE_RESOLVE_DIRNAMES, "runs", "reports")))


# ---- one-time migration of the raw-data area's pre-rename spelling ----------
# `raw-data/` is canonical. A `--source` created before the rename may still
# carry `raw_data/`; setup materializes the root's pristine copy under the
# canonical name exactly once, so every later command, prompt and check uses
# `raw-data/`. The operator's `--source` is never touched. Textual references
# (`raw_data/fig.png`, `raw_data\table.tsv`, `Path("raw_data")`, ...) are
# repointed in the same pass so includes and scripts stay resolvable; no
# evidence file is edited.
RAW_DATA_REPOINT_RE = re.compile(r"raw_data(?=[/\\])")
# A QUOTED bare token names the directory too: `Path("raw_data")` and
# `p='raw_data'` are path literals, not prose. Only a quoted occurrence is
# rewritten -- `load_raw_data()`/`raw_data = ...` identifiers and prose
# mentions are left alone.
RAW_DATA_REPOINT_QUOTED_RE = re.compile(r"(?<=[\"'])raw_data(?=[\"'])")
# An external URL is an identifier, not a package path: `?file=raw_data/fig.png`
# in a link must not be repointed (F15). Stash every URI-scheme span before the
# substitution, exactly as the judge-view reference rewriter does.
RAW_DATA_REPOINT_URL_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'<>]+")
RAW_DATA_REPOINT_EXTS = frozenset({
    ".tex", ".ltx", ".sty", ".cls", ".bib", ".md", ".markdown", ".rst",
    ".txt", ".sh", ".bash", ".py", ".r", ".rmd", ".rnw", ".qmd", ".m", ".jl",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".mk",
    # Text formats the old allow-list skipped even though they carry path
    # literals a script or a reader follows (F14).
    ".csv", ".tsv", ".html", ".htm", ".xml", ".ipynb", ".sql", ".svg",
    ".js", ".jsx", ".ts", ".tsx", ".css", ".do", ".sas", ".pl", ".php", ".go",
    ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".rb", ".lua", ".ps1",
    ".bat", ".cmd", ".properties", ".env", ".gitignore", ".dockerfile"})
RAW_DATA_REPOINT_NAMES = frozenset({"Makefile", "makefile", "Dockerfile",
                                    "Snakefile"})
# Binary containers that can carry a textual reference. When one is too large to
# scan, record it as a coverage gap instead of silently reporting success.
RAW_DATA_BINARY_REF_EXTS = frozenset({".docx", ".doc", ".xlsx", ".xls",
                                      ".pptx", ".ppt", ".odt", ".ods", ".odp",
                                      ".pdf", ".rtf", ".epub"})
RAW_DATA_REPOINT_MAX_BYTES = 8 * 1024 * 1024
_RAW_DATA_SCAN_CHUNK = 1024 * 1024


def _is_top_level_raw_data_ref(text: str, i: int) -> bool:
    """Does the `raw_data` at offset `i` name the top-level evidence area?

    A nested `supp/raw_data/` is ordinary submission content and is left alone.
    `../raw_data/` and `../../raw_data/` are relative references to the area and
    are repointed. A URL query/fragment value (`?file=...`, `#...`) is an
    external identifier, never the local directory.
    """
    if i <= 0:
        return True
    prev = text[i - 1]
    if prev.isalnum() or prev in "_-.":
        # `-` is part of a file name too: `my-raw_data/` merely ENDS in the
        # legacy spelling and must not be rewritten (F04).
        return False
    if prev in "&?#":
        return False
    if prev == "=":
        # `DATA=raw_data/fig.png` in a .env is a local assignment, while
        # `?file=raw_data/fig.png` is an external query value (F03/F15).
        _tok = i - 1
        while _tok > 0 and text[_tok - 1] not in " \t\r\n\"'<>":
            _tok -= 1
        return "?" not in text[_tok:i] and "#" not in text[_tok:i]
    if prev not in "/\\":
        return True
    j = i - 1
    while j > 0 and text[j - 1] == ".":
        j -= 1
    if j < i - 1:                    # the separator is under a `../` prefix
        return j <= 0 or text[j - 1] not in "=&?#"
    return False


def _repoint_raw_data_text(text: str) -> tuple:
    """(new_text, hits) with every top-level `raw_data` reference repointed."""
    urls = []

    def _stash(m) -> str:
        urls.append(m.group(0))
        return "\ue000%d\ue001" % (len(urls) - 1)

    stashed = RAW_DATA_REPOINT_URL_RE.sub(_stash, text)

    def _repoint(m) -> str:
        return RAW_DATA_DIR if _is_top_level_raw_data_ref(
            m.string, m.start()) else m.group(0)

    hits = sum(1 for m in RAW_DATA_REPOINT_RE.finditer(stashed)
               if _is_top_level_raw_data_ref(stashed, m.start()))
    hits += sum(1 for m in RAW_DATA_REPOINT_QUOTED_RE.finditer(stashed)
                if _is_top_level_raw_data_ref(stashed, m.start()))
    new = RAW_DATA_REPOINT_RE.sub(_repoint, stashed)
    new = RAW_DATA_REPOINT_QUOTED_RE.sub(_repoint, new)
    for i, url in enumerate(urls):
        new = new.replace("\ue000%d\ue001" % i, url)
    return new, hits


def _file_mentions_raw_data(p: Path):
    """Bounded binary scan for a `raw_data` token (True/False, None if unreadable).

    None is distinct from False: a file that could not be read is a coverage
    gap, not a clean scan (F05).
    """
    try:
        with p.open("rb") as f:
            tail = b""
            while True:
                chunk = f.read(_RAW_DATA_SCAN_CHUNK)
                if not chunk:
                    return False
                if b"raw_data" in tail + chunk:
                    return True
                tail = chunk[-8:]
    except OSError:
        return None


def _container_mentions_raw_data(p: Path):
    """True/False for an inspectable ZIP container; None when it cannot be read.

    OOXML/ODF/EPUB packages are DEFLATE ZIPs, so a `raw_data/` reference in
    word/document.xml, the shared strings or a slide XML is invisible to a raw
    byte scan. A None result means the caller must name the file as an
    un-inspected coverage gap instead of reporting a clean migration (R02).
    """
    try:
        with zipfile.ZipFile(p) as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                if member.file_size > RAW_DATA_REPOINT_MAX_BYTES:
                    return None
                try:
                    data = zf.read(member)
                except (OSError, RuntimeError, zipfile.BadZipFile):
                    return None
                if b"raw_data" in data:
                    return True
    except (OSError, RuntimeError, zipfile.BadZipFile):
        return None
    return False


def migrate_legacy_raw_data_area(ctx) -> dict:
    """Rename the root's pre-rename `raw_data/` area to canonical `raw-data/`.

    Called ONLY by `setup`, right after the pristine copy is made. A later
    command must refuse a root that still carries `non-revised/raw_data/`
    (`legacy_input_area_problems`), never repeat this rename on the pristine
    tree (F10). Returns
    {"migrated", "repointed_files", "repointed_refs", "unreadable",
    "binary_refs"}.

    A source that carries BOTH spellings as DIRECTORIES is refused: the root
    must hold exactly one raw-data area, under the canonical name. A top-level
    entry merely NAMED `raw-data` that is not a directory is refused too: the
    legacy directory is NOT migrated and the run stops with a named error, so
    an ambiguous/mixed package is never published (F13/F20).
    """
    info = {"migrated": False, "repointed_files": [], "repointed_refs": 0,
            "unreadable": [], "binary_refs": []}
    pristine = Path(ctx.pristine)
    legacy = pristine / RAW_DATA_SOURCE_LEGACY_DIR
    canonical = pristine / RAW_DATA_DIR
    try:
        is_area = legacy.is_dir() or (legacy.is_symlink() and legacy.resolve().is_dir())
    except OSError:
        is_area = False
    if not is_area:
        if legacy.exists() or legacy.is_symlink():
            # A non-directory at the legacy name is NOT an area to migrate; it
            # was copied as ordinary content and the canonical area would be
            # created empty beside it. Fail closed instead of publishing it.
            die(f"--source carries a non-directory legacy {RAW_DATA_SOURCE_LEGACY_DIR}: "
                f"only a directory (or a link to one) can be migrated to "
                f"{RAW_DATA_DIR}/")
        return info
    try:
        canonical_is_dir = (canonical.is_dir()
                            or (canonical.is_symlink() and canonical.resolve().is_dir()))
    except OSError:
        canonical_is_dir = False
    if canonical_is_dir:
        # After setup only the canonical spelling may exist in the root. Two
        # evidence areas would make the corpus ambiguous, and silently dropping
        # either one is not an option (evidence is read-only).
        die(f"--source carries BOTH {RAW_DATA_SOURCE_LEGACY_DIR}/ and {RAW_DATA_DIR}/; "
            f"keep one raw-data area (the canonical {RAW_DATA_DIR}/) and re-run setup")
    if canonical.exists() or canonical.is_symlink():
        # A regular FILE (or a broken link) named `raw-data` blocks the
        # canonical evidence area. Merely WARNING left the legacy directory in
        # the package, where `raw_data/submit*` files became submission content
        # (F13). Refuse instead of publishing an ambiguous/mixed package.
        die(f"--source carries a non-directory {RAW_DATA_DIR} beside "
            f"{RAW_DATA_SOURCE_LEGACY_DIR}/: the canonical evidence area cannot be created. "
            f"Rename/remove the {RAW_DATA_DIR} file and re-run so the legacy area migrates.",
            code=2)
    try:
        with writable_parent_for_replace(legacy):
            legacy.rename(canonical)
    except OSError as e:
        die(f"could not rename {RAW_DATA_SOURCE_LEGACY_DIR}/ to the canonical "
            f"{RAW_DATA_DIR}/ in {pristine}: {e}")
    info["migrated"] = True

    _mig_gaps = []
    for p in _iter_tree_files(pristine, gaps=_mig_gaps):
        try:
            if not p.is_file() or p.is_symlink():
                continue
            rel = p.relative_to(pristine)
        except (OSError, ValueError):
            continue
        if is_evidence_rel(rel.as_posix()):
            continue                    # evidence content is never edited
        # `Path('.gitignore').suffix` is "" -- a bare dotfile must match its
        # full name, not only its suffix (F03).
        is_text = (p.suffix.lower() in RAW_DATA_REPOINT_EXTS
                   or p.name.lower() in RAW_DATA_REPOINT_EXTS
                   or p.name in RAW_DATA_REPOINT_NAMES)
        try:
            size = p.stat().st_size
        except OSError:
            info["unreadable"].append(rel.as_posix())
            continue
        if not is_text:
            # A .docx/.csv-style reference cannot be rewritten safely here, but
            # it must never disappear silently: name the file (F14).
            suffix = p.suffix.lower()
            if size > RAW_DATA_REPOINT_MAX_BYTES:
                # Every skipped file is a coverage gap, not just the container
                # extensions (R02).
                info["unreadable"].append(rel.as_posix())
                continue
            if suffix in RAW_DATA_BINARY_REF_EXTS:
                # A real OOXML/ODF/EPUB package hides the token in a DEFLATE
                # member; inspect the members before calling it clean (R02).
                found = _container_mentions_raw_data(p)
                if found is True:
                    info["binary_refs"].append(rel.as_posix())
                elif found is None:
                    if _file_mentions_raw_data(p):
                        info["binary_refs"].append(rel.as_posix())
                    else:
                        # Cannot decompress it (for example a PDF/legacy .doc):
                        # name the un-inspected container instead of reporting a
                        # clean migration.
                        info["unreadable"].append(rel.as_posix())
                continue
            found = _file_mentions_raw_data(p)
            if found is True:
                info["binary_refs"].append(rel.as_posix())
            elif found is None:
                # Unreadable is a NAMED gap, never a clean result (F05).
                info["unreadable"].append(rel.as_posix())
            continue
        try:
            if size > RAW_DATA_REPOINT_MAX_BYTES:
                info["unreadable"].append(rel.as_posix())
                continue
            # Snapshot the timestamps BEFORE reading: on a strictatime mount the
            # read itself advances atime, and restoring that post-read value
            # would lose the author's access time (F16).
            st = p.stat()
            mode = stat.S_IMODE(st.st_mode)
            atime_ns, mtime_ns = st.st_atime_ns, st.st_mtime_ns
            raw = p.read_bytes()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            info["unreadable"].append(rel.as_posix())
            continue
        new_text, hits = _repoint_raw_data_text(text)
        if not hits:
            continue
        new = new_text.encode("utf-8")
        try:
            # SECURITY: write atomically through the no-follow writer. A direct
            # write_bytes followed a path swapped to a symlink after the
            # pre-check and truncated the author's file in place on a crash.
            # A read-only package file/directory is handled by the atomic
            # replace (the author's recorded mode is applied to the new inode
            # and the parent's temporary write bit is restored).
            with writable_parent_for_replace(p):
                write_bytes_atomic(p, new, mode=mode)
        except OSError:
            info["unreadable"].append(rel.as_posix())
            continue
        # Keep the author's timestamps: the copy's mtimes are provenance the
        # anonymity checks read, and a name-only normalization must not move
        # them to the setup time.
        with contextlib.suppress(OSError, NotImplementedError):
            os.utime(p, ns=(atime_ns, mtime_ns), follow_symlinks=False)
        info["repointed_files"].append(rel.as_posix())
        info["repointed_refs"] += hits
    for _gap in _mig_gaps:
        if _gap not in info["unreadable"]:
            info["unreadable"].append(_gap)
    return info


def report_raw_data_migration(info: dict, label: str = "setup") -> None:
    """Print the one migration report every caller shares."""
    if info.get("migrated"):
        print(f"[{label}] raw-data area:          renamed {RAW_DATA_SOURCE_LEGACY_DIR}/ to the "
              f"canonical {RAW_DATA_DIR}/ in non-revised/; repointed "
              f"{info.get('repointed_refs', 0)} reference(s) in "
              f"{len(info.get('repointed_files') or [])} file(s)")
    if info.get("binary_refs"):
        _b = list(info["binary_refs"])
        print(f"[{label}] WARNING: {len(_b)} binary/binary-container file(s) mention "
              f"{RAW_DATA_SOURCE_LEGACY_DIR} and were NOT rewritten (a .docx/.pdf/xlsx "
              f"reference cannot be repointed safely): " + ", ".join(_b[:5])
              + (" ..." if len(_b) > 5 else ""))
    if info.get("unreadable"):
        _u = list(info["unreadable"])
        print(f"[{label}] WARNING: {len(_u)} file(s) could not be scanned for "
              f"{RAW_DATA_SOURCE_LEGACY_DIR}/ references (binary/undecodable/oversized): "
              + ", ".join(_u[:5]) + (" ..." if len(_u) > 5 else ""))


def _refresh_migrated_pin_digests(ctx, renamed_bases) -> None:
    """Keep renamed pin/winner digests, metadata and round records in step.

    `pinned_integrity` compares `corpus_tree_digest(documents)` with the
    recorded digest. A feedback-area rename changes the manifest keys, so the
    old digest would report the pin as changed (F20/F37). Only pins/winners
    whose directories were actually renamed are refreshed; the owning round
    record and its `round<r>_winner.json` follow the same rename.
    """
    if not renamed_bases:
        return
    state = getattr(ctx, "state", None)
    root = getattr(ctx, "root", None)
    if root is None or not isinstance(state, dict):
        return
    renamed = set()
    for b in renamed_bases:
        try:
            renamed.add(str(Path(b).resolve()))
        except (OSError, RuntimeError):
            renamed.add(str(Path(b)))
    if not renamed:
        return
    pins = state.get("pinned") if isinstance(state, dict) else None
    root_p = Path(root)
    pins_dir = Path(getattr(ctx, "pins_dir", None) or root_p / PIN_DIRNAME)
    reports_dir = Path(getattr(ctx, "reports_dir", None) or root_p / "reports")
    rounds = state.get("rounds") if isinstance(state.get("rounds"), dict) else {}

    def _round_dir_key(path: Path) -> str:
        try:
            return str(path.resolve())
        except (OSError, RuntimeError):
            return str(path)

    if isinstance(pins, list):
        for pin in pins:
            if not isinstance(pin, dict):
                continue
            pid = str(pin.get("id") or "")
            if not _safe_state_segment(pid):
                continue
            docs = pins_dir / pid / "documents"
            if _round_dir_key(docs) not in renamed:
                continue
            try:
                new_digest = corpus_tree_digest(docs)
            except OSError:
                continue
            if not new_digest:
                continue
            if new_digest != pin.get("digest"):
                pin["digest"] = new_digest
                meta_path = docs.parent / "meta.json"
                if meta_path.is_file():
                    try:
                        meta = read_json(meta_path, revive=False, lenient=True)
                        if isinstance(meta, dict):
                            meta["digest"] = new_digest
                            write_json_atomic(meta_path, meta)
                    except (OSError, TypeError, ValueError):
                        pass
            for _key, rrec in rounds.items():
                if not isinstance(rrec, dict):
                    continue
                if (str(rrec.get("pin_id") or "") == pid
                        or str(rrec.get("pin") or "") == pid):
                    rrec["pin_digest"] = new_digest

    for _key, rrec in rounds.items():
        if not isinstance(rrec, dict):
            continue
        rnum = rrec.get("round") or _key
        try:
            rnum = int(rnum)
        except (TypeError, ValueError):
            continue
        wd_rel = str(rrec.get("winner_dir") or f"round{rnum}_winner")
        wd = root_p / wd_rel
        if _round_dir_key(wd) not in renamed or not wd.is_dir():
            continue
        try:
            wdig = corpus_tree_digest(wd)
        except OSError:
            continue
        if not wdig:
            continue
        rrec["winner_digest"] = wdig
        wjson = reports_dir / f"round{rnum}_winner.json"
        if wjson.is_file():
            try:
                data = read_json(wjson, revive=False, lenient=True)
                if isinstance(data, dict) and data.get("digest") != wdig:
                    data["digest"] = wdig
                    write_json_atomic(wjson, data)
            except (OSError, TypeError, ValueError):
                pass


def _refresh_migrated_input_manifests(ctx, renamed_bases) -> dict:
    """Re-hash a run's recorded input area after the migration renamed it.

    A run's `inputs_manifest` stores the byte manifest of each read-only input
    area. Renaming a legacy feedback directory inside `runs/<id>/base` (or
    `self`) changes that area's path set, so the old manifest no longer equals
    the tree and `input_mismatches` reports "modified after the sandbox was
    built" on a resumed root. Recompute only the areas the migration actually
    renamed, before the caller saves state. Returns the pre-refresh manifests so
    a failed save can roll them back with the renames.
    """
    state = getattr(ctx, "state", None)
    runs = state.get("runs") if isinstance(state, dict) else None
    root = getattr(ctx, "root", None)
    if not isinstance(runs, dict) or root is None or not renamed_bases:
        return {}
    renamed = set()
    for p in renamed_bases:
        try:
            renamed.add(str(Path(p).resolve()))
        except (OSError, RuntimeError):
            continue
    if not renamed:
        return {}
    before = {}
    for rid, rec in runs.items():
        if not isinstance(rec, dict):
            continue
        im = rec.get("inputs_manifest")
        if not isinstance(im, dict):
            continue
        sb = contained_under_or_none(root, rec.get("sandbox"))
        if sb is None:
            continue
        refreshed = False
        for area in list(im):
            p = contained_under_or_none(sb, area)
            if p is None:
                continue
            try:
                key = str(p.resolve())
            except (OSError, RuntimeError):
                continue
            if key not in renamed or not p.is_dir():
                continue
            if not refreshed:
                before[rid] = copy.deepcopy(im)
                refreshed = True
            im[area] = hash_manifest(p, follow_dir_links=True)
    return before


def migrate_legacy_feedback_areas(ctx, record_manifest: bool = False) -> dict:
    """Rename the root's pre-2026-12-10 feedback areas to their hyphenated names.

    `setup` calls it right after the pristine copy (the operator's `--source` is
    never touched). A WRITING command calls it with `record_manifest=True` for a
    root created before the rename and synced with `sync-code`: without that,
    the underscore area would silently stop being evidence (its files would be
    scanned, counted and judged as manuscript). A tree carrying BOTH spellings
    is refused: the root must hold exactly one area per name, and silently
    dropping either one would discard evidence.
    """
    info = {"migrated": [], "bases": [], "renamed": []}
    # A unit caller (or a context built before the root was bound) may carry no
    # pristine path: there is nothing to migrate, and retry must not crash.
    pristine = getattr(ctx, "pristine", None)
    if not pristine:
        return info
    pristine = Path(pristine)
    # The format-fixed `working_original/` copy is the round's REAL source
    # (`materialize_a1` copies it into `base/`). Renaming only the pristine
    # copy left the removed underscore spelling inside every round sandbox, so
    # the postcheck charged the stage for an input it never created. Migrate
    # both trees; each rename is recorded once.
    work_src = None
    try:
        work_src = Path(working_original_dir(ctx))
    except (OSError, RuntimeError):
        work_src = None
    targets = [pristine]
    if work_src is not None and work_src != pristine and work_src.is_dir():
        targets.append(work_src)
    # A resumed old root ALSO carries frozen copies that later commands read as
    # a corpus: a pin's documents/ (the next round's base) and a sandbox's
    # base/ (materialize_a1 copies it). Leaving the removed spelling there made
    # `verify_readonly_raw_data` fail a package the migration was supposed to
    # fix (F20). Attempt archives are resumed too, so their base/ is included.
    _root = getattr(ctx, "root", None)
    if _root is not None:
        _pins = Path(getattr(ctx, "pins_dir", None) or Path(_root) / PIN_DIRNAME)
        try:
            for docs in sorted(_pins.glob("*/documents")):
                if docs.is_dir() and not docs.is_symlink():
                    targets.append(docs)
        except OSError:
            pass
        try:
            for win in sorted(Path(_root).glob("round*_winner")):
                if win.is_dir() and not win.is_symlink():
                    targets.append(win)
        except OSError:
            pass
        _runs = Path(getattr(ctx, "runs_dir", None) or Path(_root) / "runs")
        for _sub in ("base", "revised", "self"):
            for pattern in (f"*/{_sub}", f"*_try*_failed/{_sub}",
                            f"*_try*_failed-[0-9]*/{_sub}"):
                try:
                    for base in sorted(_runs.glob(pattern)):
                        if base.is_dir() and not base.is_symlink():
                            targets.append(base)
                except OSError:
                    pass
    seen = set()
    for base in targets:
        try:
            key = str(Path(base).resolve())
        except OSError:
            key = str(base)
        if key in seen:
            continue
        seen.add(key)
        for legacy, canonical in LEGACY_FEEDBACK_AREA_NAMES:
            src, dst = base / legacy, base / canonical
            try:
                is_area = src.is_dir() or (src.is_symlink() and src.resolve().is_dir())
            except OSError:
                is_area = False
            if not is_area:
                if src.exists() or src.is_symlink():
                    die(f"{base} carries a non-directory legacy {legacy}: only a "
                        f"directory (or a link to one) can be migrated to "
                        f"{canonical}")
                continue
            if dst.exists() or dst.is_symlink():
                die(f"{base} carries BOTH {legacy}/ and {canonical}/; keep one feedback "
                    f"area (the canonical {canonical}/) and re-run setup", code=2)
            try:
                with writable_parent_for_replace(src):
                    src.rename(dst)
            except OSError as e:
                die(f"could not rename {legacy}/ to the canonical {canonical}/ in {base}: {e}")
            info["migrated"].append((legacy, canonical))
            info["bases"].append(Path(base).name)
            info["renamed"].append((Path(base), legacy, canonical))
            if record_manifest and base == pristine:
                _rename_manifest_prefix(ctx, legacy, canonical)
    # A renamed sandbox input changes the recorded manifest but not its bytes:
    # recompute only the affected areas so `input_mismatches` stays a
    # byte-identity check rather than a rename alarm (R03).
    info["inputs_before"] = _refresh_migrated_input_manifests(
        ctx, {Path(base) for base, _legacy, _canonical in info["renamed"]})
    _refresh_migrated_pin_digests(
        ctx, {Path(base) for base, _l, _c in info["renamed"]})
    return info


def _rename_manifest_prefix(ctx, legacy: str, canonical: str) -> int:
    """Move a renamed area's entries in the recorded `source_manifest`.

    The setup-time manifest stores corpus-relative paths, so after the rename
    `human_review_feedback/x` must read `human-review-feedback/x` or
    `pristine_integrity` reports every file as added/removed.
    """
    state = getattr(ctx, "state", None)
    man = state.get("source_manifest") if isinstance(state, dict) else None
    files = man.get("files") if isinstance(man, dict) else None
    if not isinstance(files, dict):
        return 0
    moved = {}
    for key in list(files):
        head, sep, rest = key.partition("/")
        if head == legacy:
            moved[canonical + sep + rest] = files.pop(key)
    files.update(moved)
    man["count"] = len(files)
    return len(moved)


def ensure_root_layout_for_command(ctx, command: str) -> list:
    """One-time layout migration for a pre-rename root on a writing command.

    Returns the [(legacy, canonical)] renames performed. `state.json` is saved
    only when something moved; an ordinary invocation writes nothing.
    """
    info = migrate_legacy_feedback_areas(ctx, record_manifest=True)
    migrated = info.get("migrated") or []
    if not migrated:
        return []
    report_feedback_area_migration(info, command, Path(ctx.pristine).name)
    # The recorded digest describes the tree the root STARTED from. After a
    # rename the path set changed, so leaving `original_digest` unchanged makes
    # `materialize_a1` reject the canonical base ("base/ does not match its
    # source"). Recompute both the version digest and the content fingerprint
    # from the migrated working original, and keep the template-stage record in
    # step when that stage is the actual round-1 source.
    _old = {k: (ctx.state or {}).get(k)
            for k in ("original_digest", "original_content_fingerprint")}
    _tpl = (ctx.state or {}).get("template_stage")
    _old_tpl = _tpl.copy() if isinstance(_tpl, dict) else _tpl
    try:
        src = Path(working_original_dir(ctx))
        if src.is_dir():
            _digest = manifest_digest(manifest_for_sources([(src, "", CORPUS_EXCLUDE_TOP)]))
            _fp = corpus_content_set_fingerprint([(src, "", CORPUS_EXCLUDE_TOP)])
            ctx.state["original_digest"] = _digest
            ctx.state["original_content_fingerprint"] = _fp
            ctx.state["original_rule_version"] = BOOKKEEPING_RULE_VERSION
            _tpl = (ctx.state or {}).get("template_stage")
            if isinstance(_tpl, dict) and _tpl.get("ok"):
                _tpl["digest"] = _digest
                _tpl["content_fingerprint"] = _fp
                _tpl["rule_version"] = BOOKKEEPING_RULE_VERSION
    except (OSError, RuntimeError) as exc:
        print(f"[{command}] WARNING: the feedback area rename could not be recorded in "
              f"state.json ({exc})", file=sys.stderr)
    try:
        ctx.save_state()
    except (OSError, RuntimeError) as exc:
        # The rename and the recorded digest MUST travel together. If the save
        # fails, the next invocation sees no legacy area and returns before
        # recomputing, so state.json would keep the PRE-rename digest forever
        # and `materialize_a1` would reject the migrated base (F21). Roll the
        # rename back instead: the old root is then exactly as it was and the
        # next writing command retries the migration.
        _rollback_failed = []
        for base, legacy, canonical in reversed(info.get("renamed") or []):
            try:
                with writable_parent_for_replace(base / canonical):
                    (base / canonical).rename(base / legacy)
            except OSError:
                _rollback_failed.append(str(base / canonical))
            else:
                if isinstance(ctx.state, dict):
                    if base == Path(ctx.pristine):
                        _rename_manifest_prefix(ctx, canonical, legacy)
                    for key, value in _old.items():
                        ctx.state[key] = value
                    if _old_tpl is None:
                        ctx.state.pop("template_stage", None)
                    else:
                        ctx.state["template_stage"] = _old_tpl
        # The input manifests were refreshed for the RENAMED tree; restore the
        # pre-refresh values so the in-memory state matches the rolled-back
        # paths (the save failed, so state.json itself is unchanged).
        if isinstance(ctx.state, dict):
            for _rid, _old_im in (info.get("inputs_before") or {}).items():
                _rec = (ctx.state.get("runs") or {}).get(_rid)
                if isinstance(_rec, dict):
                    if _old_im is None:
                        _rec.pop("inputs_manifest", None)
                    else:
                        _rec["inputs_manifest"] = _old_im
        # The pin digest/meta above were refreshed for the RENAMED tree; after
        # the rollback recompute them from the restored paths as well.
        _refresh_migrated_pin_digests(
            ctx, {Path(base) for base, _l, _c in info.get("renamed") or []})
        print(f"[{command}] WARNING: the feedback area rename could not be saved to "
              f"state.json ({exc}); "
              + ("the rename was rolled back and will be retried"
                 if not _rollback_failed else
                 "the rename could NOT be rolled back for: "
                 + ", ".join(_rollback_failed[:5])), file=sys.stderr)
        if _rollback_failed:
            # Some canonical directories now exist while state.json still
            # records the old paths/digest: a half-migrated root. Continuing
            # makes the next stage run against two disagreeing layouts, so fail
            # closed with the paths the operator must restore.
            die(f"[{command}] the feedback area rename could not be saved to "
                f"state.json ({exc}) and could NOT be rolled back for: "
                + ", ".join(_rollback_failed[:8])
                + ". The root is HALF-MIGRATED; restore the listed path(s) by hand "
                  "before re-running.")
        return []
    return migrated


def report_feedback_area_migration(info: dict, label: str = "setup",
                                  pristine_name: str = None) -> None:
    """Print one line per renamed feedback area.

    `pristine_name` is the directory the rename actually happened in: a root
    created before the rename keeps `non_revised/` (resolved, never renamed), so
    hard-coding the canonical name would print a path that does not exist.
    """
    where = pristine_name or PRISTINE_DIR
    bases = list(info.get("bases") or [])
    for index, (legacy, canonical) in enumerate(info.get("migrated") or ()):
        # A root with BOTH `non-revised/` and `working_original/` renames the
        # same area twice; printing the pristine label for both named a path
        # the second rename never touched (F26).
        _where = bases[index] if index < len(bases) else where
        print(f"[{label}] feedback areas:        renamed {legacy}/ to the canonical "
              f"{canonical}/ in {_where}/")


def ensure_source_area_dirs(ctx) -> dict:
    """Create the documented source-package areas as EMPTY directories.

    A stage expects a stable layout, so an absent area is created empty. No
    marker file is written beside it: the generated
    `README-DIRECTORY-STRUCTURE.md` documents every special entry and states
    explicitly when it is ABSENT. An existing entry -- including a symlink --
    is never replaced.
    """
    info = {"areas": []}
    pristine = Path(ctx.pristine)
    for area in SOURCE_AREA_NAMES:
        d = pristine / area
        if not d.exists() and not d.is_symlink():
            try:
                d.mkdir(parents=True, exist_ok=True)
                info["areas"].append(area)
            except OSError as e:
                print(f"[setup] WARNING: could not create the {area}/ area: {e}",
                      file=sys.stderr)
    if info["areas"]:
        print(f"[setup] source layout:          created {len(info['areas'])} empty area(s) "
              f"in {PRISTINE_DIR}/")
    return info

# State-revealing bookkeeping is preserved outside the submission folder. The
# source copy keeps the read-only instruction/manifest families; every other
# bookkeeping artifact is moved to `<root>/reports/source-excluded/` so no stage
# or judge sandbox reads it as submission state.
SOURCE_EXCLUDED_DIRNAME = "source-excluded"


def _source_state_area_protected(rel: str) -> bool:
    """True when rel lives in an evidence area, including a pre-rename spelling.

    The canonical names are covered by `is_evidence_rel`; this helper is called
    before setup's legacy-area migrations, so `raw_data/`,
    `human_review_feedback/` and `llm_review_feedback/` (and their inert
    `.disabled`/`.off` spellings) must be protected too. Evidence is read-only:
    moving a bookkeeping-named file out of it would silently drop source data.
    """
    if is_evidence_rel(rel):
        return True
    top = str(rel or "").replace("\\", "/").lstrip("/").split("/", 1)[0]
    legacy = [RAW_DATA_SOURCE_LEGACY_DIR,
              *(old for old, _canonical in LEGACY_FEEDBACK_AREA_NAMES)]
    for name in legacy:
        if top == name:
            return True
        suffix = top[len(name) + 1:] if top.startswith(name + ".") else ""
        if suffix.strip().lower() in DISABLED_EVIDENCE_SUFFIXES:
            return True
    return False


def _move_source_state_bookkeeping(ctx) -> list:
    """Move non-evidence state bookkeeping out of non-revised/.

    Returns the package-relative paths moved. The files are copied to
    `<root>/reports/source-excluded/` with that relative layout, then removed
    from the pristine copy. The protected evidence areas (raw-data/ and the
    feedback areas) are never touched. A legacy in-corpus `change-history.md`
    is also seeded into the root's sibling history file for append continuity.
    """
    root = Path(ctx.pristine)
    excluded_root = Path(ctx.reports_dir) / SOURCE_EXCLUDED_DIRNAME
    moved = []
    try:
        files = _iter_tree_files(root)
    except OSError as exc:
        print(f"[setup] WARNING: could not scan {root} for source-state files: {exc}",
              file=sys.stderr)
        return moved
    for p in files:
        try:
            rel = p.relative_to(root).as_posix()
        except ValueError:
            continue
        if _source_state_area_protected(rel) or not is_source_state_bookkeeping(p.name):
            continue
        target = excluded_root / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            write_bytes_atomic(target, p.read_bytes())
            try:
                p.unlink()
            except OSError:
                # A copied source directory may still carry its read-only mode;
                # restore it after removing our own copy of the state file.
                _mode = stat.S_IMODE(p.parent.stat().st_mode)
                os.chmod(p.parent, _mode | stat.S_IWUSR | stat.S_IXUSR)
                try:
                    p.unlink()
                finally:
                    os.chmod(p.parent, _mode)
        except OSError as exc:
            print(f"[setup] WARNING: could not move source state file {rel} out of "
                  f"{PRISTINE_DIR}/: {exc}", file=sys.stderr)
            continue
        moved.append(rel)
    # A pre-relocation in-corpus history becomes the new root's persistent
    # sibling history; the sibling is outside the submission and `decide`
    # appends to it there.
    for rel in moved:
        p = Path(rel)
        if p.parent.as_posix() not in ("", ".") or p.name.lower() not in (
                "change-history.md", "change_history.md",
                FINAL_CLEAN_CHANGE_HISTORY_NAME):
            continue
        target = Path(ctx.root) / FINAL_CLEAN_CHANGE_HISTORY_NAME
        if target.exists() or target.is_symlink():
            continue
        try:
            write_bytes_atomic(target, (excluded_root / rel).read_bytes())
        except OSError as exc:
            print(f"[setup] WARNING: could not keep the legacy change history "
                  f"outside {PRISTINE_DIR}/: {exc}", file=sys.stderr)
    return moved


AUTO_INFER = "auto-infer"
# Any of these at a level means "not decided here; ask the next level".
AUTO_TRIGGERS = ("auto-infer", "auto", "infer")


def embedded_pipeline_config(source) -> dict:
    """The venue/journal/article-type record a published corpus carries.

    `publish_final_clean` writes `paper-refine.config.json` into the published
    corpus (a bookkeeping file, excluded from the corpus identity). A later
    `setup --source <that corpus>` reads it so the next run starts from the same
    venue instead of guessing one.
    """
    try:
        p = Path(source) / PAPER_REFINE_CONFIG_NAME
    except TypeError:
        return {}
    if not p.is_file() or p.is_symlink():
        return {}
    data = read_json(p, revive=False, lenient=True)
    return data if isinstance(data, dict) else {}


def _venue_catalogue(profiles=()) -> str:
    """One block per visible profile, for the inference prompt and its audit.

    `profiles` lets the caller show a FIXED profile that is not in the shipped
    store: an inference whose venue is already decided (in particular the
    re-resolution after `--auto-journal` authors a profile) must validate both
    the venue id and the article type against that profile, and the
    independent config-fill audit reads this catalogue as its authority. A
    profile passed here overrides the shipped entry with the same id, so a
    rebuilt profile's real article types are the ones shown.
    """
    overrides = {}
    for prof in profiles or ():
        if isinstance(prof, VenueProfile):
            overrides[str(prof.id)] = prof
    lines = []
    for vid in sorted(set(available_venue_profiles()) | set(overrides)):
        prof = overrides.get(vid)
        if prof is None:
            try:
                prof = load_venue_profile(vid)
            except VenueProfileError:
                continue
        lines.append(f"- id: {vid}  label: {prof.label}")
        desc = str(prof.description or "").strip()
        if desc:
            lines.append(f"  about: {desc[:240]}")
        journals = prof.known_journals()
        if journals:
            lines.append("  journals: " + ", ".join(journals[:8]))
        lines.append("  article types: " + ", ".join(prof.article_type_ids() or ["(none)"]))
    return "\n".join(lines)


def _manuscript_excerpt(source, limit: int = 6000) -> str:
    # Never let an empty/unresolvable source mean "the current directory": that
    # turned one bad `--source ''` into a scan of the entire checkout while the
    # inference prompt was being built (2026-12-13). A prompt without an excerpt
    # is degraded; a prompt that walks 10 M files is a hang.
    try:
        raw = str(source or "").strip()
        if not raw or not Path(os.path.expanduser(raw)).is_dir():
            return ""
        docs = corpus_text_documents([(Path(source), "", ())])
    except Exception:                                                 # noqa: BLE001
        return ""
    chunks = []
    for name, rows in docs:
        text = " ".join(t for t, _ref, head in rows if not head)
        if text.strip():
            chunks.append(f"--- {name} ---\n{text.strip()[:limit]}")
    return ("\n\n".join(chunks))[:limit]


def _inference_agent_cmd(args) -> list:
    """The argv used for venue inference: flag > env > the default agent preset."""
    def _parse(text):
        try:
            v = json.loads(str(text))
        except ValueError:
            return None
        return [str(x) for x in v] if isinstance(v, list) and v else None
    raw = getattr(args, "infer_agent_cmd", None)
    if raw:
        cmd = _parse(raw)
        if not cmd:
            die('--infer-agent-cmd needs a JSON argv list, e.g. [\"dsh\", ...]', code=2)
        return cmd
    for name in ("PAPER_INFER_AGENT_CMD", "PAPER_AGENT_CMD"):
        env = os.environ.get(name)
        if not env:
            continue
        try:
            raw_cmd = json.loads(env)
        except ValueError:
            die(f"{name} must be a JSON argv list, e.g. [\"dsh\"]", code=2)
        if not isinstance(raw_cmd, list) or not raw_cmd:
            die(f"{name} must be a non-empty JSON argv list", code=2)
        return [str(x) for x in raw_cmd]
    try:
        return [str(x) for x in resolve_agent_cmd("dsh", None)]
    except SystemExit:
        return []
    except Exception:                                                 # noqa: BLE001
        return []


def guideline_prompt_section(text) -> str:
    """The guideline block handed to the inference agent, with the rule stated.

    The author's guideline is the FIRST thing the model reads. A field the
    guideline answers is used verbatim; a field it does not answer is the
    model's to decide from the profiles and the manuscript.
    """
    body = str(text or "").strip()
    if not body:
        return ""
    return (
        "## Author-provided instruction (READ THIS FIRST)\n\n"
        "This is the author's own decision. If it answers the venue, the journal\n"
        "or the article type you are asked for, USE THAT ANSWER VERBATIM and do\n"
        "not contradict it. If it does not answer a field, decide that field\n"
        "yourself from the profiles and the manuscript.\n\n"
        + body[:4000] + "\n\n")


# The file kinds the role-assignment session may see. A package is usually a
# handful of DOCX/TeX files plus attachments; the cap keeps the prompt bounded
# on a corpus with hundreds of figures.
DOCUMENT_CANDIDATE_SUFFIXES = (".docx", ".doc", ".pdf", ".tex", ".md", ".txt",
                               ".rtf", ".odt", ".bib", ".bbl")


def document_candidates(root, limit: int = 80, gaps: list = None) -> list:
    """[(package-relative path, size in bytes)] for the role-assignment session.

    Every document-like, non-bookkeeping file under the package, sorted by path
    so the prompt is reproducible. Evidence areas are INCLUDED: the operator
    (and the session) may legitimately want `raw-data/` or a previous journal's
    copy classified as evidence, and `is_non_manuscript_rel` keeps those out of
    the prose scans whatever the answer says. Unreadable directories are named
    as gaps instead of silently hiding their documents (F29).
    """
    try:
        root = Path(str(root or "")).expanduser()
        if not root.is_dir():
            return []
    except (OSError, ValueError):
        return []
    found = []

    def _walk_error(exc):
        rel = getattr(exc, "filename", None) or str(exc)
        try:
            rel = Path(rel).relative_to(root).as_posix()
        except (OSError, ValueError, TypeError):
            rel = str(rel)
        if gaps is not None:
            gaps.append(rel)
        print(f"warning: document_candidates cannot read directory {rel}: {exc}",
              file=sys.stderr)

    for dirpath, dirnames, filenames in os.walk(str(root), onerror=_walk_error):
        dirnames[:] = sorted(d for d in dirnames
                             if not d.startswith(".") and d != "__pycache__")
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file() or name.startswith("~$"):
                continue
            if path.suffix.lower() not in DOCUMENT_CANDIDATE_SUFFIXES:
                continue
            try:
                if is_bookkeeping_name(name):
                    continue
                rel = path.relative_to(root).as_posix()
                size = path.stat().st_size
            except OSError:
                continue
            found.append((rel, size))
            if len(found) >= limit:
                return found
    return found


def document_candidate_excerpts(root, rows, per_file: int = 600, total: int = 6000) -> str:
    """A bounded visible-text excerpt for each candidate document.

    The role-assignment session (and the independent audit) must classify a file
    from the file's OWN content, not from a name heuristic: the motivating
    package's main manuscript was named "...Feedback..." and was excluded from
    `_manuscript_excerpt` precisely by that heuristic. Read each candidate with
    the same readers the package scans use, and cap the whole block so a large
    corpus cannot make the inference prompt unbounded.
    """
    try:
        root = Path(str(root or "")).expanduser()
    except (OSError, ValueError):
        return ""
    chunks, used = [], 0
    text_exts = {".tex", ".ltx", ".md", ".markdown", ".txt", ".bib", ".bbl"}
    for rel, _size in rows or []:
        if used >= total:
            break
        p = root / str(rel or "")
        ext = p.suffix.lower()
        text = ""
        try:
            if ext == ".docx":
                paras = _docx_paragraphs(p)
                if paras:
                    text = " ".join(paras)
            elif ext == ".pdf":
                text = _pdf_text(p) or ""
            elif ext in text_exts:
                text = read_text_bounded(p) or ""
        except Exception:                                            # noqa: BLE001
            text = ""
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        piece = text[:min(per_file, total - used)]
        chunks.append(f"--- {rel} ---\n{piece}")
        used += len(piece)
    return "\n\n".join(chunks)


def _parse_document_flags(values) -> list:
    """`--document ROLE=PATH` (repeatable) -> document items; dies on a bad value."""
    items = []
    for raw in values or []:
        text = str(raw or "").strip()
        role, sep, path = text.partition("=")
        if not sep or not role.strip() or not path.strip():
            die(f"--document {text!r} must be ROLE=PATH (roles: "
                f"{', '.join(document_role_vocabulary())})", code=2)
        items.append({"path": path.strip(), "role": role.strip().lower(),
                      "role_source": "operator", "submission": True})
    return items


def resolve_document_items(args, embedded=None) -> tuple:
    """(items, source) for the document roles, from the highest level that has them.

    The operator's `--document ROLE=PATH`, then `PAPER_DOCUMENTS` (the same JSON
    shape), then the carried `paper-refine.config.json`. The inference session is
    the LAST level and is asked only when this returns nothing.
    """
    items = _parse_document_flags(getattr(args, "document", None))
    if items:
        return items, "operator"
    raw = (os.environ.get("PAPER_DOCUMENTS") or "").strip()
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            die("PAPER_DOCUMENTS is not valid JSON (expected the `documents` shape: a "
                "list of {\"path\": ..., \"role\": ...}, or an object with an "
                "`items` list)", code=2)
        if isinstance(data, dict):
            data = data.get("items")
        if not isinstance(data, list):
            die("PAPER_DOCUMENTS must be a list of {\"path\", \"role\"} objects (or an "
                "object with an `items` list)", code=2)
        _mapping, _problems = validate_document_items(data)
        if _problems:
            die("PAPER_DOCUMENTS: " + "; ".join(_problems), code=2)
        return list(data), "env"
    carried = (embedded or {}).get("documents") if isinstance(embedded, dict) else None
    if carried is not None:
        # Validate the declared value BEFORE unwrapping it: a present but
        # damaged documents object (missing/None/non-list `items`) must be
        # refused, not silently treated as absent and replaced by heuristics
        # (F40).
        _mapping, _problems = validate_document_items(carried)
        if _problems:
            die("the carried paper-refine.config.json documents: "
                + "; ".join(_problems), code=2)
        doc_items = carried.get("items") if isinstance(carried, dict) else carried
        if isinstance(doc_items, (list, tuple)) and doc_items:
            return list(doc_items), "corpus-config"
    return [], ""


def documents_fill_required(args, venue, journal, article_type, have_roles) -> bool:
    """Whether a post-venue document-role config-fill stage is needed.

    Document roles are never inferred before the venue/journal profile is
    resolved. After that resolution, missing roles are filled by a separate
    config-fill mode; when the operator has already decided the venue, journal
    and article type, that session is opt-in (`--infer-documents`,
    `PAPER_INFER_DOCUMENTS`) and the run otherwise warns that the name
    heuristics decide which files are measured. Roles already specified by a
    higher level are never re-asked.
    """
    if have_roles:
        return False
    if not venue or not journal or not article_type:
        return True
    optin = getattr(args, "infer_documents", None)
    if optin is None:
        optin = str(os.environ.get("PAPER_INFER_DOCUMENTS") or "").strip().lower() in (
            "1", "true", "yes", "on")
    return bool(optin)


def infer_venue_selection(source, cmd, timeout: int = DEFAULTS["timeout"], fixed_venue=None,
                          guideline_text: str = "", want_documents: bool = False,
                          auto_journal: bool = True, write_audit: str = "on",
                          want_article_type: bool = True,
                          article_type_only: bool = False,
                          documents_only: bool = False,
                          fixed_journal: str = "",
                          execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> dict:
    """Run ONE config-fill mode of the three-stage configuration workflow.

    The modes are separate so each decision is made against the evidence that
    exists when it is made:
      * venue mode (``want_article_type=False``, ``want_documents=False``):
        venue and journal only;
      * article-type mode (``article_type_only=True`` after the final profile
        exists): the best type among that profile's real types;
      * document mode (``documents_only=True``): file roles only, after the
        profile exists and only when roles are not already all configured.

    Every answer is validated before it is used: an invented venue id, an
    article type the final profile does not carry, an unparseable answer, or a
    role map the validator refuses is a FAILED inference, never a silent default.
    With `fixed_venue` the venue is already decided by a higher-precedence
    level and is not asked for.
    """
    if not cmd:
        return {"error": "no inference agent command configured"}
    fixed = None
    if isinstance(fixed_venue, VenueProfile):
        fixed = fixed_venue
    elif fixed_venue:
        try:
            fixed = load_venue_profile(str(fixed_venue))
        except VenueProfileError:
            fixed = None
    if fixed is not None:
        if article_type_only:
            _fj = f"`{fixed_journal}`" if str(fixed_journal or "").strip() else "(none yet)"
            head = (
                "# Article type selection\n\n"
                f"The venue is ALREADY decided: `{fixed.id}` ({fixed.label}); the journal\n"
                f"is {_fj}. Select ONLY the best article type for that venue from the\n"
                "manuscript excerpt; do not change the venue or the journal.\n\n"
                "## The venue's real article types\n\n"
                f"- id: {fixed.id}  label: {fixed.label}\n"
                f"  article types: {', '.join(fixed.article_type_ids() or ['(none)'])}\n\n")
        elif documents_only:
            _fj = f"`{fixed_journal}`" if str(fixed_journal or "").strip() else "(none yet)"
            head = (
                "# Document role assignment\n\n"
                f"The venue is ALREADY decided: `{fixed.id}` ({fixed.label}); the journal\n"
                f"is {_fj}. Do not change the venue or the journal and do not select an\n"
                "article type. Assign the package documents their roles from the file\n"
                "excerpts and the manuscript excerpt below.\n\n")
        elif want_article_type:
            head = (
                "# Target journal and article type\n\n"
                f"The venue is ALREADY decided: `{fixed.id}` ({fixed.label}). Choose the\n"
                "journal and the article type for that venue from the manuscript excerpt.\n"
                "Do not change the venue.\n\n"
                "## The fixed venue\n\n"
                f"- id: {fixed.id}  label: {fixed.label}\n"
                f"  journals: {', '.join(fixed.known_journals()[:8]) or '(none listed)'}\n"
                f"  article types: {', '.join(fixed.article_type_ids() or ['(none)'])}\n\n")
        else:
            head = (
                "# Target journal selection\n\n"
                f"The venue is ALREADY decided: `{fixed.id}` ({fixed.label}). Choose the\n"
                "journal for that venue from the manuscript excerpt. Do not change the\n"
                "venue or select an article type yet.\n\n"
                "## The fixed venue\n\n"
                f"- id: {fixed.id}  label: {fixed.label}\n"
                f"  journals: {', '.join(fixed.known_journals()[:8]) or '(none listed)'}\n"
                f"  article types: {', '.join(fixed.article_type_ids() or ['(none)'])}\n\n")
    else:
        head = (
            "# Target venue selection\n\n"
            "Read the manuscript excerpt and choose the single best venue profile for\n"
            "submission. Prefer the journal the manuscript itself targets or names. If\n"
            "the manuscript names a journal that none of the installed profiles covers,\n"
            "choose the `generic` profile (it accepts any journal) and put that journal's\n"
            "exact name in `journal`; use `generic` with an empty `journal` ONLY when no\n"
            "journal can be discerned. Choose on the manuscript's evidence alone; do not\n"
            "favour any one installed profile.\n\n"
            + ("The operator enabled `--auto-journal`: when the journal you report has no\n"
               "installed profile, setup will author and install that journal's venue\n"
               "profile. Still report the journal name in `journal`, choose `generic` for\n"
               "`venue`"
               + (", and name one of `generic`'s article types; that article type is\n"
                  "PROVISIONAL (the generic vocabulary is not the journal's), and setup\n"
                  "will re-resolve it against the newly authored profile's real article\n"
                  "types.\n\n" if want_article_type else
                  ". The article type is selected in a later stage, after the venue\n"
                  "profile is known.\n\n")
               if auto_journal else "")
            + "## Installed profiles\n\n" + _venue_catalogue() + "\n\n")
    role_block = ""
    if want_documents:
        _doc_gaps = []
        rows = document_candidates(source, gaps=_doc_gaps)
        role_excerpts = document_candidate_excerpts(source, rows)
        role_block = (
            "## Package documents and their roles\n\n"
            "Assign ONE role per file. Roles: "
            + ", ".join(document_role_vocabulary()) + ".\n"
            "- `main_manuscript`: the paper itself (title page, abstract, body, references).\n"
            "- `cover_letter`: the letter to the editor.\n"
            "- `supplementary_information`: the supplement that carries Table S1, Figure S1, ...\n"
            "- `response_to_reviewers`: an authors' reply to reviewers.\n"
            "- `figure`, `supplementary_file`: a single figure or data attachment.\n"
            "- `archive`, `evidence`: a zip/bundle or a previous journal's material.\n"
            "- `other`: anything else that is not submitted.\n"
            "A file you cannot place gets `other`; never guess a role you cannot support "
            "from the file's own content.\n\n"
            + ("\n".join(f"- {rel} ({size} bytes)" for rel, size in rows)
               or "(no readable document)")
            + ("\n- WARNING: unreadable directory gap(s): " + ", ".join(_doc_gaps)
               if _doc_gaps else "")
            + "\n\n"
            + ("### File excerpts\n\n" + role_excerpts + "\n\n"
               if role_excerpts else "")
            + "## Hand-off markers\n\n"
              "Report every spelling of the author hand-off marker you find in those files.\n"
              "The pipeline's canonical spelling is `AUTHOR_TO_COMPLETE`; an author may have\n"
              "written the three-word form (the words AUTHOR, TO and COMPLETE separated by\n"
              "spaces) or a casing variant. Report each spelling you actually saw with the\n"
              "file it appears in and how many times; do NOT report a spelling you did not\n"
              "see, and do not edit any file (the package is read-only).\n\n")
    answer_docs = (
        ',"documents": [{"path": "<one of the paths above>", "role": "<role>",'
        ' "submission": true|false, "evidence": "<one sentence>"}],'
        '"markers": [{"path": "<file>", "spelling": "<the exact spelling>", "count": 0}]'
        if want_documents else "")
    excerpt = _manuscript_excerpt(source) or "(no readable text)"
    package_evidence = (
        "# Package evidence for the CONFIG AUDIT\n\n"
        "The writer filled `config/venue.json` from this package. Check every claim against\n"
        "the file list and the excerpt below; a role or venue the evidence does not support is\n"
        "a defect.\n\n"
        + role_block + "## Manuscript excerpt\n\n" + excerpt + "\n")
    prompt = (
        head
        + guideline_prompt_section(guideline_text)
        + "## Manuscript excerpt\n\n" + excerpt
        + "\n\n" + role_block + "## Answer\n\n"
        "Write `config/venue.json` with exactly this shape and nothing else:\n"
        '{"venue": "<profile id from the list>", '
        '"journal": "<journal name>", '
        + ('"article_type": "<one of that profile\'s article types>", '
           if want_article_type else "")
        + '"confidence": "high|medium|low", '
        '"reason": "<one sentence citing the manuscript evidence>"'
        + answer_docs + "}\n")
    sb = Path(tempfile.mkdtemp(prefix="paper-venue-infer-"))
    prompt = (write_pre_verification_block("config-fill") + "\n" + prompt
              + "\n" + write_post_self_audit_block("config-fill"))
    try:
        _fill_prof = fixed if fixed is not None else default_venue_profile()
        _fill_blocks = pageable_rule_blocks(_fill_prof, DEFAULT_AUTHOR_TO_COMPLETE)
    except Exception:                                             # noqa: BLE001
        _fill_blocks = []
    prompt = page_stage_prompt(sb, prompt, _fill_blocks, "config_fill",
                               execution_profile)
    try:
        _src_author = author_instructions_prompt_block(source)
        if _src_author and _src_author not in prompt:
            prompt = inject_author_instruction_block(prompt, _src_author)
    except Exception:                                             # noqa: BLE001
        pass
    write_text_atomic(sb / "PROMPT.md", prompt)
    # The evidence the auditor reads and the writer's prompt reads: a file list
    # plus the excerpt, so the audit can re-derive every claimed role without a
    # second copy of the whole package.
    write_text_atomic(sb / "PACKAGE.md", package_evidence)
    # The config-fill audit validates the venue id against this catalogue. A
    # fixed profile may be a just-authored auto-journal profile (or a rebuilt
    # one) and is not in the shipped store yet: it must still be the profile
    # the writer and auditor check against, or the audit blocks the valid
    # answer and setup falls back to the profile default.
    write_text_atomic(sb / "VENUE_CATALOGUE.md",
                      _venue_catalogue([fixed] if fixed is not None else ()) + "\n")
    (sb / "config").mkdir()
    rec = {"id": "venue_infer", "kind": "venue_infer", "attempts_done": 0}
    # End the session as soon as the answer is on disk: the long safety cap
    # must not make an agent that lingers after writing wait out the whole
    # budget. Require a complete record that has been stable for a moment so a
    # half-written file is never mistaken for the answer.
    _stop_state = {"mtime": None, "seen": None}

    def _venue_answer_ready() -> bool:
        path = sb / "config" / "venue.json"
        if path.is_symlink() or not path.is_file():
            return False
        try:
            data = read_json(path, revive=False, lenient=True)
            mtime = path.stat().st_mtime_ns
        except (OSError, ValueError, TypeError):
            return False
        if not isinstance(data, dict):
            return False
        if not all(str(data.get(key) or "").strip()
                   for key in (("venue", "article_type") if want_article_type else ("venue",))):
            return False
        # A journal can legitimately be unset ("no journal discerned"); the
        # key must be present so a partial write is not mistaken for the answer.
        if "journal" not in data:
            return False
        if want_documents:
            docs = data.get("documents")
            if isinstance(docs, dict):
                docs = docs.get("items")
            if not isinstance(docs, (list, tuple)):
                return False
            if not isinstance(data.get("markers"), list):
                return False
        now = time.monotonic()
        if _stop_state["mtime"] != mtime:
            _stop_state.update(mtime=mtime, seen=now)
            return False
        return now - float(_stop_state["seen"] or now) >= 2.0

    res = _execute_attempt_in(sb, rec, [str(x) for x in cmd], int(timeout),
                              prompt_name="PROMPT.md", log_name="_agent.log",
                              early_stop=_venue_answer_ready)

    def _fail(msg: str) -> dict:
        # The transcript is KEPT so the operator can see what the agent did;
        # name it in the error, or the directory is an orphan nobody finds.
        return {"error": f"{msg} (transcript kept at {sb})", "sandbox": str(sb)}

    if not (sb / "config" / "venue.json").is_file():
        return _fail("the inference agent wrote no config/venue.json"
                     + (f": {res.get('error')}" if res.get("error") else ""))
    # A WRITE agent's output is audited by an independent session, repaired only
    # from the audit's confirmed rows, and re-verified before it is used
    # (AGENTS rule 1B/1C). The fill session is a writer like any other: an
    # unchecked role map silently decides which files the whole run measures.
    if write_audit_off_value(write_audit):
        print(f"[setup] WARNING: the config-fill writer's audit/repair is OFF "
              f"(--config-fill-audit off); config/venue.json is accepted unaudited "
              f"(transcript at {sb})")
    else:
        try:
            # `retries: 0`: this audit is best-effort enrichment, not a stage. A
            # failed audit must fall back to "no declared roles" immediately rather
            # than spend the stage retry budget (and its minutes of backoff) before
            # `setup` is allowed to continue.
            _wq_out = audit_write_output(
                sb, {"id": "venue_infer", "kind": "config-fill", "round": 0,
                     "config_fill_mode": (
                         "article-type" if want_article_type else
                         ("documents" if want_documents else "venue")),
                     "write_retry_policy": {"retries": 0,
                                            "retry_backoff": 5,
                                            "retry_backoff_max": 5}},
                [str(x) for x in cmd], int(timeout), output_rel="config")
            if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
                raise ValueError(str(_wq_out.get("error") or "blocked author work"))
        except (OSError, ValueError, TypeError) as exc:
            return _fail("the config fill failed its mandatory independent audit: "
                         + str(exc)[:400])
    data = read_json(sb / "config" / "venue.json", revive=False, lenient=True)
    if not isinstance(data, dict):
        return _fail("the inference agent wrote no parseable config/venue.json"
                     + (f": {res.get('error')}" if res.get("error") else ""))
    if fixed is not None:
        prof = fixed
    else:
        vid = str(data.get("venue") or "").strip().lower()
        try:
            prof = load_venue_profile(vid)
        except VenueProfileError as e:
            return _fail(f"the inferred venue {vid!r} is not installed ({e})")
    at = (str(data.get("article_type") or "").strip().lower()
          if want_article_type else "")
    if want_article_type and not at:
        return _fail("the inference agent named no article type")
    _article_prof = prof
    # When the inference reports the generic placeholder with a journal that
    # matches a shipped profile, setup's --auto-journal remap will select that
    # shipped profile. Validate the inferred article type against the profile
    # that will actually be used, so a type valid only there (e.g. `review` in
    # frontiers-in-immunology) is not erased while a truly unknown type is a
    # failed inference (F05/F31).
    if (at and not fixed and auto_journal and str(prof.id) == "generic"):
        _jname = str(data.get("journal") or "").strip()
        if _jname:
            _jmatches = matching_venue_profiles("", journal=_jname, include_builtin=False)
            if len(_jmatches) == 1:
                try:
                    _article_prof = load_venue_profile(str(_jmatches[0]["id"]))
                except VenueProfileError:
                    _article_prof = prof
    if at and at not in _article_prof.article_type_ids():
        return _fail(f"the inferred article type {at!r} is not one of "
                     f"{_article_prof.id!r}'s article types "
                     f"(available: {', '.join(_article_prof.article_type_ids())})")
    result = {"venue": prof.id,
              "journal": str(data.get("journal") or "").strip() or prof.default_journal,
              "article_type": at,
              "confidence": str(data.get("confidence") or "").strip(),
              "reason": str(data.get("reason") or "").strip(),
              "ok": True}
    if want_documents:
        # A refused map is DROPPED, not installed: the run then measures what the
        # name heuristics pick and says so, instead of scanning half a manifest.
        raw_docs = data.get("documents")
        if raw_docs is not None:
            _mapping, _problems = validate_document_items(raw_docs)
            if _problems:
                result["documents_problems"] = _problems
            elif _mapping:
                # The validator accepts both the list and its canonical
                # `{"items": [...]}` wrapper; record only the actual items (a
                # malformed non-list answer was already reported above).
                doc_items = (raw_docs.get("items") if isinstance(raw_docs, dict)
                             else raw_docs)
                if not isinstance(doc_items, (list, tuple)):
                    doc_items = []
                result["documents"] = [
                    {"path": str(d.get("path") or "").strip(),
                     "role": str(d.get("role") or "").strip().lower(),
                     "submission": parse_document_submission(
                         d.get("submission", True))[0],
                     "role_source": "agent",
                     "evidence": str(d.get("evidence") or "").strip()}
                    for d in doc_items if isinstance(d, dict)]
        # The agent reports the marker spellings it SAW; the record is written in
        # the canonical vocabulary (`legacy` / `canonical`), never in the raw
        # spelling, so a downstream reader does not have to re-classify it.
        raw_markers = data.get("markers")
        if isinstance(raw_markers, list):
            seen = []
            for m in raw_markers:
                if not isinstance(m, dict):
                    continue
                spelling = str(m.get("spelling") or "").strip()
                if not spelling:
                    continue
                core = spelling.strip(" `'\"[]").strip()
                if re.fullmatch(r"(?i)AUTHOR_TO_COMPLETE", core):
                    kind = "canonical"
                elif author_token_key(core) == author_token_key(
                        AUTHOR_TO_COMPLETE_TOKEN):
                    kind = "legacy"        # the same words, punctuation/spacing variant
                else:
                    kind = "other"         # a variant that is not the marker at all
                try:
                    _count = max(0, int(m.get("count") or 0))
                except (TypeError, ValueError, OverflowError):
                    _count = 0
                seen.append({
                    "path": str(m.get("path") or "").strip(),
                    "spelling_class": kind,
                    "count": _count,
                })
            if seen:
                result["marker_variants"] = seen
    # A successful inference leaves no sandbox behind; a FAILED one keeps
    # its transcript and reports the path for the operator.
    # The audit chain makes its audit/verification copies READ-ONLY; a plain
    # rmtree leaves that tree behind in /tmp (and, with ignore_errors, says
    # nothing). Restore the permissions as we remove.
    rmtree_force(sb, ignore_errors=True)
    return result



def _write_component_manifest(root: Path, prefix: str = "setup") -> None:
    """Record the commits this root was frozen from (top-level repo-commits.json).

    The frozen copy has no history of its own, so the manifest is collected from
    the driver checkout and written beside the root's ``state.json`` -- never
    inside ``agent-common/``, whose contents the bundle digest covers.  A root
    re-running setup from a frozen copy has no git to collect from and keeps the
    manifest it already carries instead of failing the setup.
    """
    try:
        from agent_common import components
        # The driver's directory is the checkout to collect from.  Parts are exec'd in the
        # loader's globals, so ``__file__`` IS the driver (paper_refine_pipeline.py), not the
        # part: its parent is the checkout.  ``parents[1]`` was the directory CONTAINING the
        # checkout, and a git repo there would have had its commit recorded instead.
        source = Path(sys.argv[0]).resolve().parent
        if not (source / DRIVER_BASENAME).is_file():
            source = Path(__file__).resolve().parent
        document = components.write_manifest(
            Path(root), components.collect_components(source),
            extra={"pipeline_version": VERSION},
        )
        print(f"[{prefix}] component manifest: {components.MANIFEST_NAME} "
              f"(copy_id {document['copy_id'][:12]}, {len(document['repos'])} repositor(ies))")
    except Exception as exc:  # a provenance file must not fail a usable root
        print(f"[{prefix}] component manifest: not written "
              f"({type(exc).__name__}: {exc})")



def _refresh_sync_code_provenance(ctx, root: Path) -> None:
    """Refresh repo-commits.json and state.agent_common after sync-code (F09)."""
    ctx.state["agent_common"] = _agent_common_identity()
    _write_component_manifest(root, prefix="sync-code")


def _agent_common_identity() -> dict:
    """The shared runtime's own identity record, or a reason it is unknown.

    ``agent_common.describe()`` is the package's source of truth (version, source
    commit, dirty flag and where the commit came from).  A copy that cannot name
    its source returns ``commit: "unknown"`` there; a package that cannot be
    imported records ``source: "unavailable"`` here instead of failing setup.
    """
    try:
        from agent_common import describe
        return dict(describe())
    except Exception as exc:  # a missing or broken submodule must not fail setup
        return {
            "version": "",
            "commit": "unknown",
            "dirty": False,
            "source": "unavailable",
            "error": "%s: %s" % (type(exc).__name__, exc),
        }


PROFILE_BUILD_PENDING_KEY = "venue_pending"


def _profile_build_agent_cmd(args) -> list:
    """The argv the venue-profile AUTHORING session runs (setup's build).

    `--profile-agent-cmd` outranks the inference command (the same preset is
    used when neither is given), then the environment, then the default agent.
    A malformed explicit value is a usage error, never a silent fallback.
    """
    raw = (str(getattr(args, "profile_agent_cmd", None) or "").strip()
           or str(getattr(args, "infer_agent_cmd", None) or "").strip())
    if raw:
        try:
            cmd = json.loads(raw)
        except ValueError:
            cmd = None
        if not isinstance(cmd, list) or not cmd:
            die("--profile-agent-cmd (and --infer-agent-cmd, which it defaults to) needs "
                "a non-empty JSON argv list, e.g. [\"dsh\"]", code=2)
        return [str(x) for x in cmd]
    for name in ("PAPER_PROFILE_AGENT_CMD", "PAPER_AGENT_CMD"):
        env = os.environ.get(name)
        if not env:
            continue
        try:
            cmd = json.loads(env)
        except ValueError:
            die(f"{name} must be a JSON argv list, e.g. [\"dsh\"]", code=2)
        if not isinstance(cmd, list) or not cmd:
            die(f"{name} must be a non-empty JSON argv list", code=2)
        return [str(x) for x in cmd]
    try:
        return [str(x) for x in resolve_agent_cmd(DEFAULTS.get("agent", "dsh"), None)]
    except SystemExit:
        return []
    except Exception:                                                 # noqa: BLE001
        return []


def build_venue_profile(target_id: str, journal: str, args, timeout=None,
                        article_type: str = "") -> dict:
    """Author ONE venue-profile JSON for `target_id` with the add-venue flow.

    `setup` builds the profile when no shipped `venue_profiles/*.json` matches
    the request, and `run`/`run-decide` build it when setup POSTPONED the build.
    The work is the SAME audited authoring `add-venue` runs (one agent session +
    its independent write audit), invoked as a subprocess so the two commands
    cannot drift and so a failed authoring attempt exits here instead of
    corrupting setup's own process state. `--no-download` keeps it to the JSON
    profile; exemplars/template packs stay `add-venue`/`build-venue-templates`.

    Returns {"id", "profile", "store", "path"}; `store` is a TEMP directory the
    caller installs from (and removes). A failed or invalid build is a hard
    error: a root must never be created for a venue whose rules do not exist.
    """
    agent_cmd = _profile_build_agent_cmd(args)
    if not agent_cmd:
        die("cannot build the venue profile: no authoring agent command is configured. "
            "Pass --profile-agent-cmd '[\"dsh\"]', set PAPER_PROFILE_AGENT_CMD, or "
            "install a profile with `add-venue` and use --no-build-profile", code=2)
    seconds = int(timeout or getattr(args, "profile_timeout", 6 * 3600) or 6 * 3600)
    if seconds < 0:
        die("--profile-timeout must be a non-negative number of seconds", code=2)
    store = Path(tempfile.mkdtemp(prefix=f"paper-profile-build-{target_id}-"))
    driver = Path(__file__).resolve()
    cmd = [sys.executable, str(driver), "add-venue", target_id,
           "--profiles-dir", str(store), "--no-download",
           # The temp store is empty, but the SHIPPED store is scanned by
           # add-venue's reuse check; a forced rebuild must not be refused there.
           "--force-rebuild-profile",
           "--agent-cmd", json.dumps(agent_cmd),
           "--timeout", str(seconds)]
    # The authoring prompt is what ties the authored profile to the operator's
    # journal: add-venue's own --journal feeds `add_venue_prompt(...)`, so
    # omitting it here left the profile's journals/default_journal to a guess.
    if journal:
        cmd += ["--journal", str(journal)]
    if article_type:
        cmd += ["--article-type", str(article_type)]
    _prof = str(getattr(args, "execution_profile", EXECUTION_PROFILE_DEFAULT)
                or EXECUTION_PROFILE_DEFAULT).lower()
    if _prof in EXECUTION_PROFILES:
        cmd += ["--execution-profile", _prof]
    # Forward the resolved policy EXPLICITLY for both values: the subprocess has
    # no root config and its parser defaults to off, so an enabled policy was
    # silently dropped and the profile build ran unaudited. (F19)
    cmd += ["--add-venue-audit",
            write_audit_policy(None, args, "add_venue_audit")]
    print(f"[profile-build] {target_id}: authoring the JSON profile with "
          f"{' '.join(redact_argv(agent_cmd))} (no exemplar download); this can take a while")
    try:
        # Give the authoring driver its OWN process group: on timeout the
        # add-venue session may already have spawned the agent/Node tree, and
        # killing only the direct child left those descendants writing into the
        # temp store after it was removed.
        proc = subprocess.Popen(cmd, cwd=str(driver.parent), **_tool_popen_kwargs())
    except OSError as exc:
        shutil.rmtree(store, ignore_errors=True)
        die(f"the venue-profile build for {target_id!r} could not start: {exc}", code=2)
    try:
        proc.communicate(timeout=seconds + 120)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc)
        with contextlib.suppress(Exception):
            proc.communicate(timeout=5)
        shutil.rmtree(store, ignore_errors=True)
        die(f"the venue-profile build for {target_id!r} timed out after {seconds}s; nothing "
            f"was installed. Re-run setup, or create the profile with `add-venue` and pass "
            f"--no-build-profile", code=2)
    profile_path = store / f"{target_id}{VENUE_PROFILE_SUFFIX}"
    if proc.returncode != 0 or not profile_path.is_file():
        shutil.rmtree(store, ignore_errors=True)
        die(f"the venue-profile build for {target_id!r} failed (add-venue rc={proc.returncode})"
            + ("" if profile_path.is_file() else
               f": no {profile_path.name} was published")
            + ". Nothing was installed; the authoring output above says why. Re-run setup, "
              "or build the profile yourself with `add-venue` and pass --no-build-profile",
            code=2)
    data = read_json(profile_path, revive=False)
    if not isinstance(data, dict):
        shutil.rmtree(store, ignore_errors=True)
        die(f"the venue-profile build for {target_id!r} published an unreadable "
            f"{profile_path.name}; nothing was installed", code=2)
    try:
        profile = VenueProfile(dict(data, id=target_id), origin="add-venue (setup build)",
                               path=profile_path)
    except VenueProfileError as exc:
        shutil.rmtree(store, ignore_errors=True)
        die(f"the venue-profile build for {target_id!r} is not a valid profile: {exc}; "
            f"nothing was installed", code=2)
    print(f"[profile-build] {target_id}: built (label {profile.label!r}, "
          f"{len(profile.article_type_ids())} article type(s))")
    _TEMP_PROFILE_BUILDS.add(store)
    return {"id": target_id, "profile": profile, "store": store, "path": profile_path}


_TEMP_PROFILE_BUILDS = set()


def _cleanup_temp_profile_builds(func):
    """Remove temp profile stores a caller failed to install/clean up. (F28)"""
    def wrapper(*args, **kwargs):
        before = set(_TEMP_PROFILE_BUILDS)
        try:
            return func(*args, **kwargs)
        finally:
            for path in list(_TEMP_PROFILE_BUILDS - before):
                shutil.rmtree(Path(path), ignore_errors=True)
                _TEMP_PROFILE_BUILDS.discard(path)
    wrapper.__name__ = getattr(func, "__name__", "wrapped")
    wrapper.__doc__ = getattr(func, "__doc__", None)
    wrapper.__wrapped__ = func
    return wrapper


def _install_built_venue_profile(root: Path, build: dict) -> list:
    """Copy a built profile (and its sibling packs) into `<root>/venue_profiles/`.

    The bundle freeze ran before the build, so these bytes are NOT in the root's
    frozen copy yet. Callers re-record the module manifest afterwards, exactly
    as the `--venue-profile FILE` install does.
    """
    dest = Path(root) / VENUE_PROFILES_DIRNAME
    dest.mkdir(parents=True, exist_ok=True)
    vid = build["id"]
    installed = []
    for entry in sorted(Path(build["store"]).iterdir()):
        name = entry.name
        if name != f"{vid}{VENUE_PROFILE_SUFFIX}" and not name.startswith(vid + "."):
            continue
        if entry.is_symlink() or (dest / name).is_symlink():
            # The build store is written by an agent: preserve the same symlink
            # refusal the profile-file branch and publish_add_venue_staging use,
            # instead of copying/following outside content into the root (F23).
            # A skipped entry is a named gap, never a silent drop (R06).
            if entry.is_symlink():
                print(f"[setup] WARNING: refused a symlinked built venue-profile entry "
                      f"{name}: not installed", file=sys.stderr)
            else:
                print(f"[setup] WARNING: refused venue-profile entry {name}: the "
                      f"destination is a symlink; not installed", file=sys.stderr)
            continue
        target = dest / name
        if entry.is_dir():
            try:
                _nested_links = [q.relative_to(entry).as_posix()
                                 for q in entry.rglob("*") if q.is_symlink()]
            except OSError:
                _nested_links = ["(unreadable directory)"]
            if _nested_links:
                print(f"[setup] WARNING: refused built venue-profile directory {name}: "
                      f"contains symlinked entry(ies) "
                      f"({', '.join(sorted(_nested_links)[:5])}); not installed",
                      file=sys.stderr)
                continue
            shutil.copytree(entry, target, dirs_exist_ok=True)
        elif entry.is_file():
            shutil.copy2(entry, target)
        else:
            continue
        installed.append(name)
    # `add-venue` publishes the authored row in the temp store's README; the
    # installer used to copy only `<id>.*`, so the installed store index kept
    # listing the shipped profiles and omitted the one this root selected.
    _staged_readme = Path(build["store"]) / "README.md"
    if _staged_readme.is_file():
        try:
            _pdata = read_json(dest / f"{vid}{VENUE_PROFILE_SUFFIX}", revive=False)
            _merge_readme_row(_staged_readme, dest / "README.md", vid,
                              _pdata if isinstance(_pdata, dict) else None)
        except OSError as exc:
            print(f"[setup] WARNING: could not merge the authored venue_profiles/README.md "
                  f"row for {vid!r}: {exc}")
    return installed


def _apply_author_placeholder_override(ctx, args) -> None:
    """`run --tolerate-author-tokens [LIST]` on an existing root (recorded).

    The value is persisted: every stage of the invocation and every later
    command reads the same contract, and a decision can name the gap. `""`
    turns the mode off again (the strict refusal contract).
    """
    raw = getattr(args, "tolerate_author_tokens", None)
    if raw is None:
        return
    value = _validate_author_tokens(raw)
    if value:
        ctx.cfg["author_tokens"] = value
        print(f"[run] author tokens:            tolerating {', '.join(value)} -- an author-only "
              f"item carrying one of them is ACCEPTED")
    else:
        ctx.cfg.pop("author_tokens", None)
        print("[run] author tokens:            off (author-only items are author work; the "
              "stage refuses)")
    ctx.state["config"] = ctx.cfg
    write_json_atomic(ctx.cfg_path, ctx.cfg)
    ctx.save_state()


@_cleanup_temp_profile_builds
def _ensure_pending_venue_built(ctx, args) -> None:
    """Build the venue profile a `setup --no-build-profile` postponed.

    `run`/`run-decide` calls this BEFORE the first stage (and before
    `venue_profile_of`): a postponed root carries the generic placeholder rules
    and no profile file, and no stage may execute on those. The build uses the
    same audited add-venue authoring, installs into the root's frozen
    `venue_profiles/`, replaces the placeholder snapshot and clears the pending
    record. It never runs once the root has run records: changing the venue
    after a round was planned would mix rule sets, so that root must be set up
    again.
    """
    pending = (ctx.cfg or {}).get(PROFILE_BUILD_PENDING_KEY)
    if not isinstance(pending, dict):
        return
    target = str(pending.get("id") or "").strip()
    if not target:
        die(f"pipeline_config.json records {PROFILE_BUILD_PENDING_KEY} without an id; "
            f"re-run setup", code=2)
    if ctx.state.get("runs"):
        die(f"the venue-profile build was postponed at setup, but this root already has "
            f"run record(s): its rounds were planned for another venue. Re-run setup for "
            f"a root with the built profile", code=2)
    print(f"[run] venue profile:            the setup postponed the build; authoring "
          f"{target!r} now")
    wanted = str(pending.get("article_type") or "").strip().lower()
    _build_args = argparse.Namespace(
        profile_agent_cmd=(getattr(args, "profile_agent_cmd", None)
                           or pending.get("profile_agent_cmd")),
        infer_agent_cmd=(getattr(args, "infer_agent_cmd", None)
                         or pending.get("infer_agent_cmd")),
        profile_timeout=(getattr(args, "profile_timeout", None)
                         or pending.get("profile_timeout")),
        add_venue_audit=write_audit_policy(ctx, args, "add_venue_audit"),
        execution_profile=execution_profile_of(ctx))
    build = build_venue_profile(target, str(pending.get("journal") or ""),
                                _build_args, article_type=wanted)
    installed = _install_built_venue_profile(ctx.root, build)
    profile = build["profile"]
    wanted_source = (str(pending.get("article_type_source") or "").strip() or "operator")
    _pending_source = getattr(args, "source", None) or str(ctx.pristine)
    _pending_journal = (str(pending.get("journal") or "").strip()
                        or profile.default_journal)
    if (not wanted and wanted_source != "auto-infer"
            and len(profile.article_type_ids()) == 1):
        # A single-type profile with no LLM-inferred article decision leaves
        # exactly one possible type; selecting it is deterministic, not an
        # unaudited choice. Mirrors the setup-stage single-type rule.
        wanted, wanted_source = profile.article_type_ids()[0], "profile-default"
        print(f"[run] note: the venue {profile.id!r} has only one article type "
              f"{wanted!r}; it is selected without an LLM decision")
    elif wanted_source == "auto-infer" or not wanted:
        # Stage 3 of the deferred three-stage workflow: the profile now exists,
        # so select the article type from its real types and independently audit
        # the config record. The provisional generic answer is never accepted.
        _follow_source = _pending_source
        _follow_cmd = _inference_agent_cmd(_build_args)
        if _follow_cmd:
            _follow = infer_venue_selection(
                _follow_source, _follow_cmd,
                int(getattr(args, "infer_timeout", None)
                    if getattr(args, "infer_timeout", None) is not None
                    else DEFAULTS["timeout"]),
                fixed_venue=profile,
                fixed_journal=_pending_journal,
                guideline_text=read_guideline_text_from_source(_follow_source),
                want_documents=False, auto_journal=False, article_type_only=True,
                write_audit=write_audit_policy(ctx, args, "config_audit"),
                execution_profile=execution_profile_of(ctx))
            _follow_at = str(_follow.get("article_type") or "").strip().lower()
            if _follow.get("ok") and _follow_at in profile.article_type_ids():
                wanted, wanted_source = _follow_at, "auto-infer"
            elif len(profile.article_type_ids()) == 1:
                wanted, wanted_source = profile.article_type_ids()[0], "profile-default"
                print(f"[run] note: the venue {profile.id!r} has only one article type "
                      f"{wanted!r}; it is selected without an LLM decision")
            else:
                _why = ("returned no valid article type"
                        + (f" ({_follow.get('error')})" if _follow.get("error") else "")
                        if not _follow.get("ok") else
                        f"returned {_follow_at!r}, which is not one of the profile's types")
                die(f"the postponed venue profile {profile.id!r} was built, but its "
                    f"article-type decision could not be established: the article-type "
                    f"fill stage {_why} (available: "
                    f"{', '.join(profile.article_type_ids())}). No unaudited profile "
                    f"default is used. Pass `--article-type <id>` explicitly or "
                    f"re-run setup.", code=2)
        else:
            if len(profile.article_type_ids()) == 1:
                wanted, wanted_source = profile.article_type_ids()[0], "profile-default"
                print(f"[run] note: no inference agent command is configured; the venue "
                      f"{profile.id!r} has only one article type {wanted!r}, so it is "
                      f"selected without an LLM decision")
            else:
                die(f"the postponed venue profile {profile.id!r} needs an article-type "
                    f"selection, but no inference agent command is configured "
                    f"(available: {', '.join(profile.article_type_ids())}). Pass "
                    f"`--article-type <id>` explicitly or configure an inference agent.",
                    code=2)
    elif wanted and wanted not in profile.article_type_ids():
        if wanted_source == "operator":
            die(f"unknown article type {wanted!r} for venue {profile.id!r} "
                f"(available: {', '.join(profile.article_type_ids())}). "
                f"`set-venue --list` shows the venues; `set-article-type --list` the types "
                f"of an existing root. A profile that does not carry your venue's types can "
                f"be extended with `set-venue <id> --profile FILE`.", code=2)
        print(f"[run] WARNING: the built profile {profile.id!r} has no article type "
              f"{wanted!r}; using its default {profile.article_type_id!r}")
        wanted = ""
    if wanted:
        profile = profile.with_article_type(wanted)
    # Deferred document-role inference runs AFTER the deferred profile build.
    _pending_doc_items = None
    _pending_doc_source = ""
    _pending_markers = []
    _cfg_docs = ctx.cfg.get("documents") if isinstance(ctx.cfg, dict) else None
    _existing_docs = (_cfg_docs.get("items") if isinstance(_cfg_docs, dict) else None)
    if pending.get("fill_documents") and not _existing_docs:
        _doc_cmd = _inference_agent_cmd(_build_args)
        if _doc_cmd:
            _docs = infer_venue_selection(
                _pending_source, _doc_cmd,
                int(getattr(args, "infer_timeout", None)
                    if getattr(args, "infer_timeout", None) is not None
                    else DEFAULTS["timeout"]),
                fixed_venue=profile, fixed_journal=_pending_journal,
                guideline_text=read_guideline_text_from_source(_pending_source),
                want_documents=True, auto_journal=False,
                want_article_type=False, documents_only=True,
                write_audit=write_audit_policy(ctx, args, "config_audit"),
                execution_profile=execution_profile_of(ctx))
            if _docs.get("ok") and _docs.get("documents"):
                _pending_doc_items = list(_docs["documents"])
                _pending_doc_source = "auto-infer"
                _pending_markers = list(_docs.get("marker_variants") or [])
                print(f"[run] documents:                LLM assigned "
                      f"{len(_pending_doc_items)} role(s) -> using them")
            else:
                print("[run] WARNING: the document-role fill stage failed: "
                      + str(_docs.get("error") or "no valid role map"))
        else:
            print("[run] WARNING: no document roles are declared and no inference "
                  "agent command is configured for the document-role fill stage")
    # The snapshot's provenance is the only audit trail for the authored rules:
    # point it at the INSTALLED file, not the temp store removed below. (F26)
    profile.path = (ctx.root / VENUE_PROFILES_DIRNAME
                    / f"{profile.id}{VENUE_PROFILE_SUFFIX}")
    snapshot = profile.to_dict()
    snapshot["origin"] = profile.describe_origin()
    snapshot["recorded"] = utcnow()
    journal = str(pending.get("journal") or "").strip() or profile.default_journal
    ctx.cfg.update({"venue": profile.id, "journal": journal,
                    "venue_source": "run-build",
                    "venue_profile": snapshot,
                    "article_type": profile.article_type_id,
                    "article_type_source": (wanted_source if wanted else "profile-default")})
    if not pending.get("journal") and journal:
        ctx.cfg["journal_source"] = "profile-default"
    if _pending_doc_items:
        ctx.cfg["documents"] = {
            "manifest_version": 1,
            "source": _pending_doc_source or "auto-infer",
            "items": [dict(item, path=document_path_without_token(item.get("path")))
                      for item in _pending_doc_items],
        }
        ctx.cfg["documents_source"] = _pending_doc_source or "auto-infer"
        ctx.cfg["marker_variants"] = _pending_markers
    ctx.cfg.pop(PROFILE_BUILD_PENDING_KEY, None)
    ctx.state["config"] = ctx.cfg
    write_json_atomic(ctx.cfg_path, ctx.cfg)
    try:
        ctx.state.setdefault("pipeline", {}).setdefault("modules", {})[
            VENUE_PROFILES_DIRNAME] = asset_dir_digest(ctx.root, VENUE_PROFILES_DIRNAME)
    except Exception:                                                 # noqa: BLE001
        pass
    ctx.save_state()
    print(f"[run] venue profile:            built {profile.id!r} "
          f"({', '.join(installed) or 'profile installed'}); the root now enforces its rules")
    shutil.rmtree(Path(build["store"]), ignore_errors=True)
    _TEMP_PROFILE_BUILDS.discard(Path(build["store"]))


def _validate_author_tokens(value) -> list:
    """The operator's tolerated author markers, validated ([] = off/strict)."""
    if value is None:
        return []
    tokens = normalize_author_tokens(value)
    if not tokens and str(value).strip():
        die("--tolerate-author-tokens needs at least one printable token of at most "
            "60 characters (comma-separated), or omit the flag", code=2)
    return tokens


def _ctx_author_tokens(ctx) -> list:
    return normalize_author_tokens((getattr(ctx, "cfg", None) or {}).get("author_tokens"))


def _author_placeholder_suffix(ctx) -> str:
    """The author-token rule appended to a WRITER prompt ("" when off)."""
    tokens = _ctx_author_tokens(ctx)
    return "\n\n" + author_placeholder_rule(tokens) if tokens else ""


def setup_feedback_candidate(path: Path, source: Path) -> bool:
    """Is this --source file an auto-detected HUMAN journal-feedback letter?

    Mirrors `journal_feedback_files`' fallback instead of testing the name
    alone: an author's response/rebuttal or cover letter is not the journal's
    letter, and original-submission copies, disabled areas, bookkeeping files
    and the LLM-feedback area never are either (F28).
    """
    p = Path(path)
    try:
        rel = p.relative_to(source).as_posix()
    except ValueError:
        return False
    if is_bookkeeping_name(p.name) or is_non_submitted_readme_name(p.name):
        return False
    if is_original_submission_rel(rel) or is_disabled_evidence_rel(rel):
        return False
    if evidence_area_of(rel) == LLM_FEEDBACK_DIR:
        return False
    return is_journal_feedback_name(p.name) and not journal_authored_reply_name(p.name)


@_cleanup_temp_profile_builds
def cmd_setup(args) -> None:
    rounds = int(args.rounds)
    # The venue is resolved BEFORE anything is created, so an unknown venue id
    # fails without leaving a half-built root behind. `--caption-limit` is
    # optional here: without it the venue profile's own default applies (0 for
    # a venue that publishes no legend number), and the resolved value is what
    # the config records.
    _raw_venue = getattr(args, "venue", None)
    venue_arg = str(_raw_venue or "").strip()
    if _raw_venue is not None and not venue_arg:
        die("--venue needs a venue id; an explicitly empty value is not 'use the default'",
            code=2)
    venue_profile_file = str(getattr(args, "venue_profile", None) or "").strip()
    _raw_journal = getattr(args, "journal", None)
    journal_arg = str(_raw_journal or "").strip()
    _journal_cli_auto = journal_arg.lower() in AUTO_TRIGGERS
    if _raw_journal is not None and not journal_arg:
        # `--journal ''` was silently read as "flag absent" and recorded the
        # profile default; refuse it like `--venue ''` (F29).
        die("--journal needs a journal name; an explicitly empty value is not 'use the "
            "profile default'", code=2)
    if journal_arg and not _journal_cli_auto:
        # The same one-line/160-character rule `set-journal`/`set-venue` apply:
        # setup is the ONLY route that reached the config (and every stage
        # prompt) unvalidated, so a newline or an overlong name was accepted at
        # root creation and rejected only afterwards.
        journal_arg = _validate_journal_name(journal_arg)
    _raw_article = getattr(args, "article_type", None)
    article_arg = str(_raw_article or "").strip().lower()
    _article_cli_auto = article_arg in AUTO_TRIGGERS
    if _raw_article is not None and not article_arg:
        die("--article-type needs an article-type id; an explicitly empty value is not "
            "'use the default'", code=2)
    _raw_auto_journal = getattr(args, "auto_journal", "on")
    auto_journal = (str("on" if _raw_auto_journal is None else _raw_auto_journal)
                    .strip().lower() not in ("off", "false", "0", "no"))
    _raw_infer_timeout = getattr(args, "infer_timeout", None)
    if _raw_infer_timeout is not None and int(_raw_infer_timeout) < 0:
        die("--infer-timeout must be a non-negative number of seconds", code=2)
    _raw_profile_timeout = getattr(args, "profile_timeout", None)
    if _raw_profile_timeout is not None and int(_raw_profile_timeout) < 0:
        die("--profile-timeout must be a non-negative number of seconds", code=2)
    strict_venue = bool(getattr(args, "strict_venue", False))
    # REFUSE AN EMPTY `--source` BEFORE ANY VENUE WORK (2026-12-13). The guard
    # used to sit after venue resolution; when a venue was already decided (env
    # or corpus config) but the journal/article type were not, setup built the
    # inference prompt first, and `_manuscript_excerpt("")` resolved "" to the
    # CURRENT DIRECTORY and scanned the whole checkout (`.git`, debug_runs, ...).
    # `setup --source ''` then hung until a caller's timeout (test_f035_empty_source
    # hit its 180 s cap) instead of exiting 2 in ~1 s. The reason string is the
    # same contract, just enforced at the door.
    if not str(getattr(args, "source", "") or "").strip():
        die("--source must name a non-empty directory: an empty value resolves to the current "
            "working directory and would copy the whole tree (including .git) as the pristine "
            "corpus", code=2)

    # DECISION PRECEDENCE (2026-12-13), identical for venue, journal and article
    # type: command line > environment > the source corpus' config > the LLM.
    # `auto-infer` (or `auto`/`infer`) at ANY level means "not decided here, ask
    # the next level"; an empty value is simply unset. There is NO built-in
    # venue default -- the NeoHeteroclitic package was retargeted to Nature
    # Biotechnology by exactly that default.
    # Every level is TRACED: the console (and the run log that mirrors it) says
    # which source was tried, why it was skipped and which one decided. The same
    # lines are written to reports/resolution.log once the root exists.
    _trace = []

    def _say(field, text):
        line = f"[resolve] {field}: {text}"
        print(line)
        _trace.append(line)

    def _decide(field, *levels):
        for _src, _label, _val in levels:
            _v = str(_val or "").strip()
            if not _v:
                _say(field, f"{_label} is unset -> next level")
            elif _v.lower() in AUTO_TRIGGERS:
                _say(field, f"{_label} = {_v!r} (defer) -> next level")
            else:
                _say(field, f"{_label} = {_v!r} -> using it")
                return _v, _src
        return "", ""

    _embedded = embedded_pipeline_config(getattr(args, "source", None))
    _cfg_name = PAPER_REFINE_CONFIG_NAME
    # The author-provided instruction outranks the LLM: its `venue:` /
    # `journal:` / `article-type:` settings are read BEFORE any inference and
    # only a CLI flag, the environment or the carried config can precede them.
    _guide = read_guideline_settings_from_source(getattr(args, "source", None))
    _guide_label = guideline_source_label(getattr(args, "source", None))
    # `--venue-profile FILE` IS a command-line decision: read its id before the
    # chain so the run neither invokes the inference agent nor refuses under
    # --strict-venue while the operator supplied the profile (the full
    # validation below still runs, and a broken file still dies).
    _file_venue_id = ""
    if venue_profile_file:
        try:
            _pf_probe = Path(venue_profile_file).expanduser()
            _pf_data = read_json(_pf_probe, revive=False)
            if isinstance(_pf_data, (dict, list)):
                _file_venue_id = VenueProfile(_pf_data, origin="profile file",
                                              path=_pf_probe).id
        except (VenueProfileError, OSError):
            _file_venue_id = ""
    venue_arg, _venue_source = _decide(
        "venue",
        # An explicit `--venue` outranks the file: if the two disagree, the
        # later validation dies instead of silently ignoring the flag.
        ("operator", "--venue", venue_arg),
        ("operator", "--venue-profile", _file_venue_id),
        ("env", "PAPER_VENUE/PAPER_DEFAULT_VENUE",
         os.environ.get("PAPER_VENUE") or os.environ.get("PAPER_DEFAULT_VENUE")),
        ("corpus-config", f'{_cfg_name}["venue"]', _embedded.get("venue")),
        ("guideline", f'{_guide_label}["venue"]', _guide.get("venue")))
    journal_arg, _journal_source = _decide(
        "journal",
        ("operator", "--journal", journal_arg),
        ("env", "PAPER_JOURNAL", os.environ.get("PAPER_JOURNAL")),
        ("corpus-config", f'{_cfg_name}["journal"]', _embedded.get("journal")),
        ("guideline", f'{_guide_label}["journal"]', _guide.get("journal")))
    article_arg, _article_source = _decide(
        "article type",
        ("operator", "--article-type", article_arg),
        ("env", "PAPER_ARTICLE_TYPE", os.environ.get("PAPER_ARTICLE_TYPE")),
        ("corpus-config", f'{_cfg_name}["article_type"]', _embedded.get("article_type")),
        ("guideline", f'{_guide_label}["article-type"]', _guide.get("article_type")))
    # A carried journal/article type belongs to the carried venue: when a
    # different venue is in force, that value is not evidence about this paper.
    _carried_venue = str(_embedded.get("venue") or "").strip()
    if _carried_venue and venue_arg and _carried_venue.lower() != venue_arg.lower():
        if _journal_source == "corpus-config":
            journal_arg, _journal_source = "", ""
        if _article_source == "corpus-config":
            article_arg, _article_source = "", ""
    # ---- the SHIPPED venue_profiles/ store: match, build, or postpone ------
    # (2026-12-14) `setup` resolves the request against the profiles shipped
    # BESIDE the driver first: case and every non-alphanumeric character are
    # ignored and ONE edit is tolerated, so `--venue FrontiersInGenetics` finds
    # `frontiers-in-genetics.json`. Exactly one match is used and copied into
    # the new root. NO match authors the JSON profile with the same audited
    # `add-venue` flow, unless `--no-build-profile` POSTPONES the build to
    # `run`/`run-decide`; `--force-rebuild-profile` rebuilds even a matched one.
    _force_profile = bool(getattr(args, "force_rebuild_profile", False))
    _defer_profile = bool(getattr(args, "no_build_profile", False))
    _built_store = None
    _prebuilt_profile = None
    _pending_profile = None
    _shipped_match_path = None
    if venue_profile_file and (_force_profile or _defer_profile):
        die("--venue-profile installs an explicit profile file: --force-rebuild-profile and "
            "--no-build-profile do not apply to it", code=2)
    if not venue_profile_file and (venue_arg or journal_arg):
        if _force_profile and _defer_profile:
            die("--force-rebuild-profile and --no-build-profile contradict each other "
                "(rebuild now vs postpone the build)", code=2)
        if _defer_profile and strict_venue:
            die("--strict-venue cannot be combined with --no-build-profile: the venue's "
                "rules do not exist yet", code=2)
        _existing_profile = None
        if venue_arg:
            try:
                _existing_profile = load_venue_profile(venue_arg)
            except VenueProfileError:
                _existing_profile = None
        if _force_profile or _existing_profile is None:
            _matches = matching_venue_profiles(
                venue_arg, journal=journal_arg, include_builtin=False)
            if len(_matches) > 1:
                die("the requested venue matches MORE THAN ONE shipped profile: "
                    + ", ".join(f"{m['id']} ({m['field']} {m['value']!r})" for m in _matches)
                    + ". Pass the exact id (`--venue <id>`)", code=2)
            if len(_matches) == 1 and not _force_profile:
                _picked = _matches[0]
                venue_arg = _picked["id"]
                _venue_source = "shipped-profile-match"
                _shipped_match_path = Path(_picked["path"])
                _say("venue", f"shipped profile {_shipped_match_path.name} matches the "
                              f"request -> using {venue_arg!r} ({_picked['field']} "
                              f"{_picked['value']!r})")
                print(f"[setup] shipped profile:        {_shipped_match_path} "
                      f"({_picked['field']} {_picked['value']!r}) -> "
                      f"{VENUE_PROFILES_DIRNAME}/{venue_arg}{VENUE_PROFILE_SUFFIX} in the "
                      f"new root")
            else:
                # A forced rebuild keeps the MATCHED file's id (rebuilding that
                # profile); only an unmatched request derives a new slug.
                _target = (_matches[0]["id"] if len(_matches) == 1
                           else (str(venue_arg).strip().lower()
                                 if venue_arg and VENUE_ID_RE.match(
                                     str(venue_arg).strip().lower())
                                 else venue_id_from_text(venue_arg or journal_arg)))
                if _defer_profile:
                    _pending_profile = {"id": _target,
                                        "venue": str(venue_arg or ""),
                                        "journal": str(journal_arg or ""),
                                        "article_type": str(article_arg or ""),
                                        "article_type_source": str(_article_source or ""),
                                        "profile_agent_cmd": getattr(args, "profile_agent_cmd", None),
                                        "profile_timeout": getattr(args, "profile_timeout", None),
                                        "infer_agent_cmd": getattr(args, "infer_agent_cmd", None)}
                    venue_arg = _target
                    _venue_source = "pending-build"
                    _say("venue", f"no shipped profile matches {_target!r} -> the build is "
                                  f"POSTPONED to run/run-decide (--no-build-profile)")
                else:
                    if _matches:
                        print(f"[setup] profile build:          rebuilding the matched "
                              f"{_target!r} (--force-rebuild-profile; this runs an agent "
                              f"session)")
                    else:
                        print(f"[setup] profile build:          no shipped profile matches "
                              f"{venue_arg or journal_arg!r}; authoring a new {_target!r} "
                              f"profile (this runs an agent session)")
                    _built = build_venue_profile(_target, str(journal_arg or ""), args,
                                                 article_type=str(article_arg or ""))
                    venue_arg = _built["id"]
                    _venue_source = "setup-build"
                    _built_store = _built["store"]
                    _prebuilt_profile = _built["profile"]
    # The venue profile's own defaults are a resolution level ABOVE the LLM: when the venue
    # is already fixed, its declared journal/article type must not be replaced by an inferred
    # value (the inference agent cannot validate a journal against the profile, and the
    # resolved journal then contradicts the explicitly chosen venue).
    _early_profile = None
    if venue_profile_file:
        try:
            _pf_early = Path(venue_profile_file).expanduser()
            _pf_data = read_json(_pf_early, revive=False)
            if isinstance(_pf_data, (dict, list)):
                _early_profile = VenueProfile(_pf_data, origin="profile file",
                                              path=_pf_early)
        except (VenueProfileError, OSError):
            _early_profile = None
    elif _prebuilt_profile is not None:
        _early_profile = _prebuilt_profile
    elif _pending_profile is not None:
        _early_profile = generic_venue_profile()
    elif venue_arg:
        try:
            _early_profile = load_venue_profile(venue_arg)
        except VenueProfileError:
            _early_profile = None
    if _early_profile is not None:
        if not journal_arg and _early_profile.default_journal:
            journal_arg, _journal_source = (
                _early_profile.default_journal, "profile-default")
        if not article_arg and _early_profile.article_type_id:
            article_arg, _article_source = (
                _early_profile.article_type_id, "profile-default")
    # The LLM is the LAST level, and it runs only for the fields still undecided.
    # The document roles follow the SAME precedence as the three fields above:
    # the operator's --document, then PAPER_DOCUMENTS, then the carried
    # paper-refine.config.json, then the inference session. They are resolved
    # here so ONE agent call can fill every still-missing value.
    _doc_items, _doc_source = resolve_document_items(args, _embedded)
    _doc_items = [i for i in _doc_items if isinstance(i, dict)]
    # The inference excerpt is a name-heuristic consumer too. Install the
    # already-declared roles BEFORE it runs, or a main manuscript whose name
    # matches the journal-feedback list is silently dropped from the excerpt the
    # venue session reads (the role override would only take effect after the
    # inference call, when the later install happens).
    configure_document_roles(
        {"manifest_version": 1, "source": _doc_source or "unset", "items": _doc_items}
        if _doc_items else None)
    # WHEN the role fill runs. The session is asked for the roles whenever it is
    # already being asked for a selection field -- one session, every missing
    # value. When the operator has decided all three fields, a fill just for the
    # roles is a NEW unattended agent call at `setup` time, so it is opt-in
    # (`--infer-documents` / `PAPER_INFER_DOCUMENTS`) and otherwise reported as a
    # warning: an operator who named the venue, journal and type asked for a
    # run with no network and no agent at setup, and the pipeline must not
    # silently spend one.
    _selection_missing = not venue_arg or not journal_arg or not article_arg
    _fill_documents = documents_fill_required(args, venue_arg, journal_arg, article_arg,
                                              bool(_doc_items))
    if _pending_profile is not None:
        # The generic placeholder article type is not a resolved selection; a
        # pending root still needs the deferred document-role stage. (F21)
        _pending_fill = documents_fill_required(
            args, venue_arg, journal_arg,
            "" if _article_source == "profile-default" else article_arg,
            bool(_doc_items))
        _fill_documents = bool(_fill_documents or _pending_fill)
        _pending_profile["fill_documents"] = bool(_fill_documents)
    _inferred = {}
    _marker_variants = []
    _venue_was_undecided = not venue_arg
    if not venue_arg or not journal_arg:
        _need = [f for f, v in (("venue", venue_arg), ("journal", journal_arg))
                 if not v]
        _say("llm", "no higher level decided " + ", ".join(_need)
             + " -> asking the inference agent"
             + (f" (venue fixed to {venue_arg!r})" if venue_arg else ""))
        _inferred = infer_venue_selection(
            getattr(args, "source", None), _inference_agent_cmd(args),
            int(getattr(args, "infer_timeout", None)
                if getattr(args, "infer_timeout", None) is not None
                else DEFAULTS["timeout"]),
            fixed_venue=(generic_venue_profile() if _pending_profile is not None
                         else (venue_arg or None)),
            guideline_text=read_guideline_text_from_source(
                getattr(args, "source", None)),
            # Document roles are NOT inferred here: the order is venue ->
            # add-venue -> every other agent. They are filled by a separate
            # config-fill stage after the final venue profile is known.
            want_documents=False,
            auto_journal=(auto_journal and _venue_was_undecided and not journal_arg),
            write_audit=write_audit_policy(None, args, "config_audit"),
            want_article_type=False,
            execution_profile=str(getattr(args, "execution_profile",
                                         EXECUTION_PROFILE_DEFAULT)
                                  or EXECUTION_PROFILE_DEFAULT))
        if not _inferred.get("ok"):
            _say("llm", "inference failed ("
                 + str(_inferred.get("error") or "no answer") + ") -> next level")
        if _pending_profile is None:
            if not venue_arg and _inferred.get("ok"):
                venue_arg, _venue_source = _inferred["venue"], "auto-infer"
                _say("venue", f"LLM chose {venue_arg!r} -> using it")
            if not journal_arg and _inferred.get("journal"):
                journal_arg, _journal_source = _inferred["journal"], "auto-infer"
                _say("journal", f"LLM chose {journal_arg!r} -> using it")
        else:
            # The postponed profile build runs later with the recorded journal;
            # apply the inference result there instead of discarding it. (F20)
            if not journal_arg and _inferred.get("journal"):
                journal_arg, _journal_source = _inferred["journal"], "auto-infer"
                _pending_profile["journal"] = journal_arg
                _pending_profile["journal_source"] = "auto-infer"
                _say("journal", f"LLM chose {journal_arg!r} -> using it")
        _marker_variants = list(_inferred.get("marker_variants") or [])
    # A journal name is validated before any profile-build subprocess is
    # launched: a malformed inferred name must fail here, not after add-venue
    # was started with it (F06). This is the one validation point; a second
    # check later produced duplicate diagnostics.
    if journal_arg:
        journal_arg = _validate_journal_name(journal_arg)
    # --auto-journal (default ON): the inference session reports the journal
    # name even when no installed profile covers it, and setup then authors
    # that journal's profile through the same audited add-venue flow. Restricted
    # to a wholly inferred selection: an explicitly chosen venue/journal keeps
    # the operator's rule set, and a journal that already matches a shipped
    # profile is left to the existing matching path.
    if (auto_journal and journal_arg and _venue_was_undecided
            and _journal_source == "auto-infer"
            and venue_arg == "generic" and _venue_source == "auto-infer"):
        _journal_matches = matching_venue_profiles(
            "", journal=journal_arg, include_builtin=False)
        if len(_journal_matches) > 1:
            die("the inferred journal matches MORE THAN ONE shipped profile: "
                + ", ".join(f"{m['id']} ({m['field']} {m['value']!r})"
                            for m in _journal_matches)
                + ". Pass the exact id (`--venue <id>`)", code=2)
        if _journal_matches:
            if _force_profile and _defer_profile:
                die("--force-rebuild-profile and --no-build-profile contradict each other "
                    "(rebuild now vs postpone the build)", code=2)
            _picked = _journal_matches[0]
            if _force_profile:
                _target = _picked["id"]
                print(f"[setup] profile build:          rebuilding the matched "
                      f"{_target!r} (--force-rebuild-profile; this runs an agent session)")
                _built = build_venue_profile(_target, str(journal_arg), args,
                                             article_type=str(article_arg or ""))
                venue_arg, _venue_source = _built["id"], "setup-build"
                _built_store = _built["store"]
                _prebuilt_profile = _built["profile"]
                _say("venue", f"inferred journal {journal_arg!r} matches shipped profile "
                              f"{_picked['id']!r} -> rebuilt it (--force-rebuild-profile)")
            else:
                venue_arg, _venue_source = _picked["id"], "shipped-profile-match"
                _shipped_match_path = Path(str(_picked["path"]))
                _say("venue", f"inferred journal {journal_arg!r} matches shipped profile "
                              f"{_picked['id']!r} -> using it")
        if not _journal_matches:
            if _force_profile and _defer_profile:
                die("--force-rebuild-profile and --no-build-profile contradict each other "
                    "(rebuild now vs postpone the build)", code=2)
            if _defer_profile and strict_venue:
                die("--strict-venue cannot be combined with --no-build-profile: the venue's "
                    "rules do not exist yet", code=2)
            _target = venue_id_from_text(journal_arg)
            if _defer_profile:
                _pending_profile = {"id": _target,
                                    "venue": "",
                                    "journal": str(journal_arg),
                                    "article_type": str(article_arg or ""),
                                    # The article type is selected in a later
                                    # config-fill stage, after this deferred
                                    # profile exists in the root.
                                    "article_type_source": str(_article_source or "auto-infer"),
                                    "profile_agent_cmd": getattr(args, "profile_agent_cmd", None),
                                    "profile_timeout": getattr(args, "profile_timeout", None),
                                    "infer_agent_cmd": getattr(args, "infer_agent_cmd", None),
                                    "fill_documents": bool(
                                        _fill_documents or documents_fill_required(
                                            args, venue_arg, journal_arg,
                                            "" if _article_source == "profile-default" else article_arg,
                                            bool(_doc_items)))}
                venue_arg, _venue_source = _target, "pending-build"
                _say("venue", f"no shipped profile matches the inferred journal "
                              f"{journal_arg!r} -> the profile build is POSTPONED to "
                              f"run/run-decide (--no-build-profile)")
            else:
                print(f"[setup] profile build:          no shipped profile matches the "
                      f"inferred journal {journal_arg!r}; authoring a new {_target!r} "
                      f"profile (--auto-journal; this runs an agent session)")
                _built = build_venue_profile(_target, str(journal_arg), args,
                                             article_type=str(article_arg or ""))
                venue_arg, _venue_source = _built["id"], "setup-build"
                _built_store = _built["store"]
                _prebuilt_profile = _built["profile"]
                _say("venue", f"the inferred journal {journal_arg!r} has no shipped profile "
                              f"-> authored and installed {venue_arg!r}")
    if not venue_arg:
        _ids = ", ".join(sorted(available_venue_profiles()))
        if strict_venue:
            die("--strict-venue: no venue selected and none could be inferred: "
                + str(_inferred.get("error") or "the inference agent did not answer")
                + ". Pass `--venue <id>` (installed: " + _ids + ").", code=2)
        print("[setup] WARNING: no venue selected and none could be inferred ("
              + str(_inferred.get("error") or "no agent answered")
              + "); falling back to the `generic` profile, which declares NO journal and "
                "NO venue rules. Pass --venue <id> (installed: " + _ids + ").")
        venue_arg, _venue_source = "generic", "generic-fallback"
    if venue_profile_file:
        # A brand-new venue on a FRESH root: setup had no way to accept a
        # profile file, while `set-venue --profile` needs an existing root --
        # the operator was told to do something impossible. Now `setup` loads
        # and installs the file into the new root itself.
        pf = Path(venue_profile_file).expanduser()
        if not pf.is_file():
            die(f"--venue-profile {venue_profile_file!r} is not a readable file", code=2)
        if pf.is_symlink():
            die(f"--venue-profile {venue_profile_file!r} is a symlink; pass the real file "
                f"so the bytes validated here are the bytes installed", code=2)
        _pdata = read_json(pf, revive=False)
        if not isinstance(_pdata, (dict, list)):
            die(f"--venue-profile {venue_profile_file!r} is not readable JSON within the "
                f"byte budget (a BOM is accepted; an oversized/unreadable file is not)",
                code=2)
        try:
            venue_profile = VenueProfile(_pdata, origin="profile file", path=pf)
        except VenueProfileError as e:
            die(f"--venue-profile {venue_profile_file!r} is not a valid venue profile: {e}",
                code=2)
        if venue_arg and venue_arg.lower() != venue_profile.id.lower():
            die(f"--venue {venue_arg!r} does not match the id {venue_profile.id!r} declared by "
                f"--venue-profile {venue_profile_file!r} (drop one of the two, or fix the id)",
                code=2)
        venue_arg = venue_profile.id
    elif _prebuilt_profile is not None:
        venue_profile = _prebuilt_profile
    elif _pending_profile is not None:
        venue_profile = generic_venue_profile()
    else:
        try:
            venue_profile = load_venue_profile(venue_arg)
        except VenueProfileError as e:
            if e.unknown:
                die(unknown_venue_message(venue_arg), code=2)
            die(str(e), code=2)
    # THREE-STAGE WORKFLOW (separation of concerns):
    #   1. fill-config (venue/journal) -- never chooses the article type;
    #   2. add-venue (match a shipped profile, author/install a new one, or
    #      postpone the build);
    #   3. config-fill in article-type mode -- selects the best type from the
    #      FINAL venue profile's real article types.
    # Stage 3 runs for every LLM-inferred flow whose article type is still
    # undecided, and its whole config record is independently audited. A
    # failed or invalid stage-3 answer is refused (never an unaudited
    # profile-default such as research-article for a review). The only
    # non-LLM path is a deterministic ONE-type profile with no successful
    # venue inference (or no inference command), where there is no choice to
    # make; every multi-type profile requires an explicit `--article-type` or
    # a successful audited fill.
    if _pending_profile is None and not article_arg:
        _stage3_source = getattr(args, "source", None)
        _stage3_cmd = _inference_agent_cmd(args)
        if (not _inferred.get("ok")
                and len(venue_profile.article_type_ids()) == 1):
            # No higher level and no successful venue inference decided this
            # flow (the deterministic generic fallback): a one-type profile
            # leaves exactly one possible article type, not a choice an LLM
            # must make or an audit could contradict.
            article_arg = venue_profile.article_type_ids()[0]
            _article_source = "profile-default"
            print(f"[setup] note: the venue {venue_profile.id!r} has only one article "
                  f"type {article_arg!r}; it is selected without an LLM decision")
        elif _stage3_cmd:
            _stage3_journal = (journal_arg or venue_profile.default_journal)
            _stage3 = infer_venue_selection(
                _stage3_source, _stage3_cmd,
                int(getattr(args, "infer_timeout", None)
                    if getattr(args, "infer_timeout", None) is not None
                    else DEFAULTS["timeout"]),
                fixed_venue=venue_profile,
                fixed_journal=_stage3_journal,
                guideline_text=read_guideline_text_from_source(_stage3_source),
                want_documents=False, auto_journal=False,
                article_type_only=True,
                write_audit=write_audit_policy(None, args, "config_audit"),
                execution_profile=str(getattr(args, "execution_profile",
                                             EXECUTION_PROFILE_DEFAULT)
                                      or EXECUTION_PROFILE_DEFAULT))
            _stage3_at = str(_stage3.get("article_type") or "").strip().lower()
            if _stage3.get("ok") and _stage3_at in venue_profile.article_type_ids():
                article_arg, _article_source = _stage3_at, "auto-infer"
                _say("article type", f"LLM chose {article_arg!r} from venue "
                                     f"{venue_profile.id!r}'s real types -> using it")
            else:
                _why = ("returned no valid article type"
                        + (f" ({_stage3.get('error')})" if _stage3.get("error") else "")
                        if not _stage3.get("ok") else
                        f"returned {_stage3_at!r}, which is not one of the venue's types")
                die(f"the article-type decision for venue {venue_profile.id!r} could "
                    f"not be established: the article-type fill stage {_why} "
                    f"(available: {', '.join(venue_profile.article_type_ids())}). No "
                    f"unaudited profile default is used. Pass `--article-type <id>` "
                    f"explicitly or re-run setup.", code=2)
        else:
            if len(venue_profile.article_type_ids()) == 1:
                article_arg = venue_profile.article_type_ids()[0]
                _article_source = "profile-default"
                print(f"[setup] note: no inference agent command is configured; the venue "
                      f"{venue_profile.id!r} has only one article type "
                      f"{article_arg!r}, so it is selected without an LLM decision")
            else:
                die(f"the venue {venue_profile.id!r} has no decided article type and no "
                    f"inference agent command is configured for the article-type fill "
                    f"stage (available: {', '.join(venue_profile.article_type_ids())}). "
                    f"Pass `--article-type <id>` explicitly or configure an inference "
                    f"agent.", code=2)
    # Stage 4 (still after add-venue): document-role inference is a separate
    # config-fill mode. It must never run before a profile that is being
    # authored exists; a deferred profile runs it at run/run-decide after its
    # build.
    if (_pending_profile is None and _fill_documents and not _doc_items):
        _doc_cmd = _inference_agent_cmd(args)
        if _doc_cmd:
            _doc_journal = journal_arg or venue_profile.default_journal
            _docs = infer_venue_selection(
                getattr(args, "source", None), _doc_cmd,
                int(getattr(args, "infer_timeout", None)
                    if getattr(args, "infer_timeout", None) is not None
                    else DEFAULTS["timeout"]),
                fixed_venue=venue_profile,
                fixed_journal=_doc_journal,
                guideline_text=read_guideline_text_from_source(
                    getattr(args, "source", None)),
                want_documents=True, auto_journal=False,
                want_article_type=False, documents_only=True,
                write_audit=write_audit_policy(None, args, "config_audit"),
                execution_profile=str(getattr(args, "execution_profile",
                                             EXECUTION_PROFILE_DEFAULT)
                                      or EXECUTION_PROFILE_DEFAULT))
            if _docs.get("ok") and _docs.get("documents"):
                _doc_items = list(_docs["documents"])
                _doc_source = "auto-infer"
                _marker_variants = list(_docs.get("marker_variants") or [])
                _say("documents", f"LLM assigned {len(_doc_items)} role(s) -> using them")
            elif _docs.get("documents_problems"):
                _say("documents", "the LLM's role map was refused ("
                     + "; ".join(str(p) for p in _docs["documents_problems"][:3])
                     + ") -> no role map")
            else:
                _say("documents", "inference failed ("
                     + str(_docs.get("error") or "no answer")
                     + ") -> no declared roles")
        else:
            print("[setup] WARNING: no document roles are declared and no inference "
                  "agent command is configured for the document-role fill stage")
    if (_pending_profile is None and article_arg
            and article_arg not in venue_profile.article_type_ids()):
        if _article_source == "operator":
            die(f"unknown article type {article_arg!r} for venue {venue_profile.id!r} "
                f"(available: {', '.join(venue_profile.article_type_ids())}). "
                f"`set-venue --list` shows the venues; `set-article-type --list` the types "
                f"of an existing root. A profile that does not carry your venue's types can "
                f"be extended with `set-venue <id> --profile FILE`.", code=2)
        if _article_source == "auto-infer":
            die(f"the inferred article type {article_arg!r} is not one of venue "
                f"{venue_profile.id!r}'s types "
                f"(available: {', '.join(venue_profile.article_type_ids())}); the "
                f"inference is refused instead of silently using the profile default",
                code=2)
        print(f"[setup] WARNING: article type {article_arg!r} ({_article_source}) is not "
              f"one of {venue_profile.id!r}'s types; the profile default is used")
        article_arg, _article_source = "", ""
    if article_arg and _pending_profile is None:
        venue_profile = venue_profile.with_article_type(article_arg)
    # A postponed build keeps the GENERIC placeholder rules (the documented
    # --no-build-profile behaviour), so the generic `article` is not the
    # operator's explicit choice: the requested type lives in venue_pending and
    # the provenance must say so instead of stamping "operator".
    article_type_source = ("pending-build" if _pending_profile is not None
                           else (_article_source or "profile-default"))
    journal = journal_arg or venue_profile.default_journal
    journal_source = (_journal_source
                      or ("pending-build" if _pending_profile is not None else
                          ("profile-default" if venue_profile.default_journal else "unset")))
    _say("venue", f"resolved {venue_profile.id} ({_venue_source or 'operator'})")
    _say("journal", f"resolved {journal!r} ({journal_source})")
    _say("article type", f"resolved {venue_profile.article_type_id} ({article_type_source})")
    # A refused map is a hard error for a value the OPERATOR set (they asked for
    # a measurement they will not get); an agent answer was already dropped above.
    _doc_report = configure_document_roles(
        {"manifest_version": 1, "source": _doc_source or "unset", "items": _doc_items}
        if _doc_items else None)
    if _doc_report["problems"]:
        die("setup: the document roles "
            + ("from " + (_doc_source or "the config") if _doc_source else "")
            + " are invalid:\n  - " + "\n  - ".join(_doc_report["problems"])
            + "\n       Roles: " + ", ".join(document_role_vocabulary())
            + ". Fix the entry and re-run `setup`.", code=2)
    _legacy_markers = [m for m in _marker_variants
                       if str(m.get("spelling_class") or "") == "legacy"]
    if _legacy_markers:
        print(f"[setup] hand-off markers:        {sum(int(m.get('count') or 0) for m in _legacy_markers)}"
              f" legacy spelling(s) in {len({m.get('path') for m in _legacy_markers})} file(s); "
              f"they are migrated on read to {AUTHOR_TO_COMPLETE_TOKEN}")
    if _doc_items:
        # The config records TOKEN-FREE names: the declaration is about which
        # document, and a later `-0x…` generation must not change the record.
        _doc_items = [dict(item, path=document_path_without_token(item.get("path")))
                      for item in _doc_items]
        _say("documents", f"resolved {len(_doc_items)} role(s) ({_doc_source or 'unset'})")
    else:
        print("[setup] WARNING: no document roles are declared, so every "
              "written-surface scan uses the FILE-NAME heuristics. A manuscript "
              "whose name matches the journal-feedback word list (feedback, "
              "referee, reviewer) is then silently dropped from the scans. "
              "Declare them with `--document ROLE=PATH` (repeatable).")
    print(f"[setup] selection:              venue {venue_profile.id} "
          f"({_venue_source or 'operator'}); journal {journal or '(none)'} "
          f"({journal_source}); article type {venue_profile.article_type_id} "
          f"({article_type_source})")
    caption_limit_source = ("operator" if getattr(args, "caption_limit", None) is not None
                            else "profile-default")
    if not journal:
        note = ("no journal configured: the prompts will say \"the target journal\" and the "
                f"venue's rule set ({venue_profile.id}) applies. Run "
                f"`set-journal <name>` at any time before or during a run to name it.")
        if strict_venue:
            die("--strict-venue: " + note, code=2)
        print(f"[setup] venue note: {note}")
    elif not venue_profile.journal_matches(journal):
        note = (f"the journal {journal!r} is not one of the journals venue profile "
                f"{venue_profile.id!r} describes ({', '.join(venue_profile.known_journals())}); "
                f"the venue's rules still apply. Use `set-venue <id>` for another rule set or "
                f"`set-journal <name>` to change the journal.")
        if strict_venue:
            die("--strict-venue: " + note, code=2)
        print(f"[setup] venue warning: {note}")
    caption_limit = int(getattr(args, "caption_limit", None)
                        if getattr(args, "caption_limit", None) is not None
                        else venue_profile.caption_default)
    format_policy = {}
    if getattr(args, "format_policy", None):
        # A FIFO at the path used to block inside Path.read_text() before the
        # handler below could run; read_text_bounded refuses a non-regular file.
        _policy_text = read_text_bounded(Path(args.format_policy).expanduser())
        if _policy_text is None:
            die(f"--format-policy {args.format_policy!r} is not readable JSON: "
                "not a regular file, or over the read budget", code=2)
        try:
            format_policy = json.loads(_policy_text)
        except ValueError as e:
            die(f"--format-policy {args.format_policy!r} is not readable JSON: {e}", code=2)
        if not isinstance(format_policy, dict):
            die("--format-policy must be a JSON object of overrides, "
                f"e.g. {{\"url_style\": \"plain\"}} (got {type(format_policy).__name__})", code=2)
        # Validate against the formatter's OWN schema (POLICY_DEFAULTS plus
        # `_POLICY_EXTRA_KEYS` and its nested type rules). A one-key copy here
        # rejected the five venue blocks the pipeline itself writes into every
        # sandbox's format_policy.json, so the canonical file could not be
        # round-tripped through `setup --format-policy` (F10).
        _fmt_mod = _format_module()
        _policy_problems = (getattr(_fmt_mod, "_policy_problems", None)
                            if _fmt_mod is not None else None)
        if _policy_problems is None:
            die("--format-policy cannot be validated: paper_docx_format.py is not "
                "available beside this loader", code=2)
        _problems = _policy_problems(format_policy)
        if _problems:
            die("--format-policy has invalid override(s): " + "; ".join(_problems),
                code=2)
    format_fix = str(getattr(args, "format_fix", DEFAULT_FORMAT_FIX) or
                     DEFAULT_FORMAT_FIX).strip().lower()
    # `--strict-artifacts [on|fix|off]` (absent = the default policy). The config
    # carries the three-valued `artifact_policy` only; the boolean compatibility
    # keys are not written or read.
    artifact_policy = str(getattr(args, "artifact_policy", None) or DEFAULT_ARTIFACT_POLICY)
    if artifact_policy not in ARTIFACT_POLICIES:
        die(f"unknown --strict-artifacts value: {artifact_policy!r} "
            f"(choose one of {', '.join(ARTIFACT_POLICIES)})", code=2)
    if format_fix not in FORMAT_FIX_MODES:
        die(f"--format-fix must be one of {', '.join(FORMAT_FIX_MODES)} (got {format_fix!r})",
            code=2)
    zotero = str(getattr(args, "zotero", DEFAULT_ZOTERO_MODE) or DEFAULT_ZOTERO_MODE).strip().lower()
    # ---- --round-indices: run a SUBSET of the built-in round schedule -------
    # `--round-indices 2 3` runs two rounds whose per-round plan follows the
    # built-in schedule's entries 2 and 3 (no rewrites); the pipeline's own
    # round numbers stay 1..K. `--round-indices -1` / `3` runs only the final
    # schedule round (no rewrites, no integrations).
    round_indices = (normalize_round_indices(getattr(args, "round_indices", None))
                     if getattr(args, "round_indices", None) else [])
    if round_indices:
        for flag, attr in (("--rewrites", "rewrites"),
                           ("--small-rewrites", "small_rewrites"),
                           ("--large-rewrites", "large_rewrites"),
                           ("--revises", "revises"),
                           ("--integrators", "integrators"),
                           ("--review-scope", "review_scope")):
            if getattr(args, attr.replace("-", "_"), None) is not None:
                die(f"--round-indices selects the per-round {flag[2:]} values from the built-in "
                    f"round schedule; do not pass {flag} with it (pass --judges for the panel "
                    f"size if you need to)", code=2)
        if int(args.rounds) != len(round_indices):
            print(f"[setup] note: --round-indices implies --rounds {len(round_indices)} "
                  f"(was --rounds {args.rounds}); using {len(round_indices)}")
        rounds = len(round_indices)
    if rounds < 1:
        # A post-parse USAGE error, like the argparse errors: the README's exit
        # table says code 2 (F62). Validated AFTER --round-indices: with an
        # explicit schedule --rounds is discarded, so `--rounds 0
        # --round-indices 2` must not be refused for the ignored value.
        die("--rounds must be >= 1", code=2)
    if rounds > MAX_ROUNDS:
        # The per-round lists are materialized in full below; an unbounded
        # --rounds allocated proportional memory and died with a raw
        # MemoryError traceback before any validation could reject it (F242).
        die(f"--rounds must be <= {MAX_ROUNDS} (got {rounds}): the per-round plan is "
            f"materialized in full and a larger value is not a runnable schedule", code=2)
    judges_list = parse_round_counts(_setup_round_arg(args, "judges"),
                                     rounds, "--judges")
    if any(j < 1 for j in judges_list):
        die(f"--judges must be >= 1 per round, got {judges_list}", code=2)
    # The pre/post champion comparison defaults to the round's judge count.
    _post_raw = getattr(args, "post_repair_judges", None)
    post_repair_judges = (list(judges_list) if _post_raw is None else
                          parse_round_counts(_post_raw, rounds,
                                             "--post-repair-judge"))
    if any(j < 1 for j in post_repair_judges):
        die(f"--post-repair-judge must be >= 1 per round, got {post_repair_judges}",
            code=2)
    # The sign rule's decision rule is "the exact one-sided sign test is
    # significant": with 2 judges the vs_original pair carries 2*2 = 4 directed
    # scores, and the smallest attainable p (4/4 losses) is 1/16 = 0.0625,
    # above VS_ORIGINAL_ALPHA. Accepting that configuration shipped a gate that
    # could never reject. Refuse it at the point the operator chooses it.
    _vs_rule = str(getattr(args, "vs_original_rule", None)
                   or VS_ORIGINAL_RULE).strip().lower()
    if _vs_rule == "sign" and any(j < 3 for j in judges_list):
        die(f"--vs-original-rule sign needs at least 3 judges in every round "
            f"(got --judges {judges_list}): the rule fails only when the exact "
            f"one-sided sign test over the pair's 2*judges directed scores is "
            f"significant at {VS_ORIGINAL_ALPHA}, and 2 judges give 4 scores whose "
            f"smallest attainable p (4/4 losses) is 1/16 = 0.0625 -- that gate "
            f"could never reject. Use the default median rule, or --judges 3.",
            code=2)
    integrators = ([ROUND_SCHEDULE[i - 1]["integrators"] for i in round_indices]
                   if round_indices else
                   parse_round_masks(_setup_round_arg(args, "integrators"), rounds, "--integrators"))
    if caption_limit < 0:
        die("--caption-limit must be >= 0 (0 = no caption suggestion at all, the default)",
            code=2)
    _stop_k = int(getattr(args, "stop_after_no_progress", 0) or 0)
    if _stop_k < 0:
        # `streak >= K` is true for every streak when K is negative, so a
        # negative value silently stopped the run after round 1 (F26).
        die("--stop-after-no-progress must be >= 0 (0 = off), got "
            f"{_stop_k}", code=2)
    if zotero not in ZOTERO_MODES:
        die(f"--zotero must be one of {', '.join(ZOTERO_MODES)} (got {zotero!r})", code=2)
    if round_indices:
        rewrites = [ROUND_SCHEDULE[i - 1]["rewrites"] for i in round_indices]
        small_rewrites = [int(m) // 2 for m in rewrites]
        large_rewrites = [int(m) - int(m) // 2 for m in rewrites]
    else:
        _rewrites_arg = getattr(args, "rewrites", None)
        _small_arg = getattr(args, "small_rewrites", None)
        _large_arg = getattr(args, "large_rewrites", None)
        if _rewrites_arg is not None and (_small_arg is not None or _large_arg is not None):
            die("--rewrites is a convenience alias for --small-rewrites and "
                "--large-rewrites; pass --rewrites, or the two split counts, not both", code=2)
        if _rewrites_arg is not None:
            # Preserve the pre-split arrangement: odd arms structural (large),
            # even arms sentence (small); so small = floor(M/2), large = ceil(M/2).
            rewrites = parse_round_counts(_rewrites_arg, rounds, "--rewrites")
            small_rewrites = [n // 2 for n in rewrites]
            large_rewrites = [n - n // 2 for n in rewrites]
        else:
            small_rewrites = parse_round_counts(
                _setup_round_arg(args, "small_rewrites"), rounds, "--small-rewrites")
            large_rewrites = parse_round_counts(
                _setup_round_arg(args, "large_rewrites"), rounds, "--large-rewrites")
            rewrites = [s + l for s, l in zip(small_rewrites, large_rewrites)]
    revises = ([ROUND_SCHEDULE[i - 1]["revises"] for i in round_indices]
               if round_indices else
               parse_round_counts(_setup_round_arg(args, "revises"),
                                  rounds, "--revises"))
    # ---- revision modes (init, options 1-4, continue) -----------------------
    # "continue" (the default) leaves every value below exactly as the operator
    # passed it: the historical workflow is unchanged.
    explicit_mode = str(getattr(args, "revision_mode", None) or "").strip()
    src_path = Path(args.source).resolve() if getattr(args, "source", None) else None
    if not explicit_mode and src_path and src_path.is_dir() \
            and llm_feedback_present_in(src_path):
        print(f"[setup] note: --source carries {LLM_FEEDBACK_DIR}/, but no journal mode is "
              f"selected; the historical guided-review/revise path will run. Pass "
              f"`--revision-mode {JOURNAL_MODE_LLM}` to use that feedback.")
    raw_revision_mode = (explicit_mode or JOURNAL_MODE_CONTINUE).strip().lower()
    revision_mode = normalize_revision_mode(raw_revision_mode)
    if revision_mode not in JOURNAL_MODES:
        die(f"--revision-mode must be one of {', '.join(JOURNAL_MODES)} (got {revision_mode!r}). "
            f"continue=the historical workflow (the pipeline's own guided-review/revise rounds), "
            f"init=author the submission in the venue's own "
            f"Word template first (the conform stage) then run the pipeline's own rounds with "
            f"no journal feedback, 1=transfer (new journal, no response letter), 2=resubmit "
            f"(same journal, letter), 3=major revision (scoped edits, letter), 4=minor "
            f"revision (scoped edits, letter), 5=llm (the false-positive-filtered "
            f"{LLM_FEEDBACK_DIR}/ review only; no journal letter, no response letter).", code=2)
    # A scoped (major/minor) mode overrides three operator policies. Remember
    # what the operator actually chose so `set-revision-mode` can restore it
    # when the root leaves the scoped mode instead of silently turning the
    # revision audit (and the probe) back on.
    scoped_mode_restore = None
    journal_feedback = [str(x) for x in (getattr(args, "journal_feedback", None) or [])
                        if str(x).strip()]
    journal_feedback_from = _validate_feedback_from(
        getattr(args, "journal_feedback_from", None) or "")
    if revision_mode == JOURNAL_MODE_LLM and (journal_feedback or journal_feedback_from):
        print(f"[setup] note: revision mode {JOURNAL_MODE_LLM!r} reads ONLY "
              f"{LLM_FEEDBACK_DIR}/; --journal-feedback/--journal-feedback-from are ignored")
    if (journal_feedback or journal_feedback_from) \
            and not JOURNAL_MODES[revision_mode]["feedback"]:
        print(f"[setup] note: revision mode {revision_mode!r} reads no journal feedback; "
              f"--journal-feedback/--journal-feedback-from are ignored")
    if revision_mode != JOURNAL_MODE_CONTINUE:
        info = JOURNAL_MODES[revision_mode]
        if info["scoped"]:
            # The plan the operator passed, saved BEFORE the scoped mode
            # normalizes it: leaving the mode must restore the custom plan, not
            # the built-in defaults (F21).
            # The operator's review_scope list is saved here, BEFORE the mode
            # truncates it to its single round. Capturing it after the
            # truncation restored only ['full'] instead of the requested
            # three-round scope (F21).
            _saved_scope = getattr(args, "review_scope", None) or DEFAULTS["review_scope"]
            if not isinstance(_saved_scope, (list, tuple)):
                _saved_scope = [x.strip() for x in str(_saved_scope).split(",") if x.strip()]
            _saved_scope = [str(x).strip().lower() for x in _saved_scope if str(x).strip()]
            _saved_plan = {
                "rounds": rounds,
                "judges": list(judges_list),
                "post_repair_judges": list(post_repair_judges),
                "rewrites": list(rewrites),
                "small_rewrites": list(small_rewrites),
                "large_rewrites": list(large_rewrites),
                "revises": list(revises),
                "integrators": list(integrators),
                "round_indices": list(round_indices) if round_indices else None,
                "review_scope": _saved_scope or ["full"],
                "review_split": str(getattr(args, "review_split", "off") or "off"),
            }
            if round_indices:
                die(f"--round-indices selects the pipeline's round schedule, but revision mode "
                    f"{revision_mode!r} forces its own single concern-scoped round; drop one of "
                    f"the two", code=2)
            # Major/minor revisions are concern-scoped by definition: no
            # rewrites, ONE revision arm, no integration and ONE round. The
            # values are normalised (not refused) and the normalisation is
            # printed, so an operator who passed the defaults learns exactly
            # what the mode changed.
            forced = []
            # `rounds` first: the per-round lists must be normalised to the
            # plan's FINAL length, or the config would say `rounds: 1` while
            # `rewrites`/`revises`/`integrators` still carry the three entries
            # the default `--rounds 3` expanded to (and `set-revision-mode`
            # would write the same mode as length-1 lists).
            if rounds != 1:
                rounds = 1
                forced.append("rounds=1 (the concerns are addressed once)")
            if judges_list != [judges_list[0]]:
                # The per-round judge list must not outlive the forced
                # single-round plan (F182).
                judges_list = judges_list[:1]
                forced.append(f"judges={judges_list[0]} (one round)")
            if post_repair_judges != [post_repair_judges[0]]:
                post_repair_judges = post_repair_judges[:1]
                forced.append(f"post_repair_judges={post_repair_judges[0]} (one round)")
            if (rewrites != [0] * rounds
                    or small_rewrites != [0] * rounds
                    or large_rewrites != [0] * rounds):
                rewrites = [0] * rounds
                small_rewrites = [0] * rounds
                large_rewrites = [0] * rounds
                forced.append("rewrites=0 (a major/minor revision may not rewrite the manuscript)")
            if revises != [1] * rounds:
                revises = [1] * rounds
                forced.append("revises=1 (concern-scoped edits are one deterministic pass)")
            if integrators != [0] * rounds:
                integrators = [0] * rounds
                forced.append("integrators=0 (nothing to integrate without rewrite arms)")
            scoped_mode_restore = {
                # `review_finding_filtering` is the canonical name; the
               # historical `audit` key is kept in step for readers of old roots.
               "review_finding_filtering": str(
                   getattr(args, "audit", DEFAULT_REVIEW_FINDING_FILTERING)
                   or DEFAULT_REVIEW_FINDING_FILTERING),
               "audit": str(getattr(args, "audit", DEFAULT_REVIEW_FINDING_FILTERING)
                            or DEFAULT_REVIEW_FINDING_FILTERING),
               "champion_audit": write_audit_policy(None, args, "champion_audit"),
                "revision_audit_chain": str(
                    getattr(args, "revision_audit_chain", "on-with-both-judged")
                    or "on-with-both-judged").lower(),
                "cold_start_review": str(getattr(args, "cold_start_review", COLD_START_REVIEW_DEFAULT)
                                    or COLD_START_REVIEW_DEFAULT).lower(),
                **_saved_plan,
            }
            if getattr(args, "audit", DEFAULT_AUDIT) not in (None, "", "off"):
                forced.append("audit off (the guided review's audits do not run in this mode)")
            args.audit = "off"
            # The post-revise chain runs in a concern-scoped revision too: its
            # object is the revision's OWN delta plus the repaired human-concern
            # findings, so it needs no general review. It remains the independent
            # check of the revised manuscript and the bounded repair applies its
            # plan without leaving the admitted concerns.

            # The scoped mode's audit is mandatory by policy, but an explicit
            # `--no-revision-audit` is the operator's opt-out: the mode must not
            # claim the chain is ON while `revision_chain_enabled` (which reads
            # `revision_audit_chain` only) records OFF. Use ONE source of truth
            # for both keys and report what is actually recorded.
            _revision_policy = str(getattr(args, "revision_audit_chain",
                                           "on-with-both-judged")
                                   or "on-with-both-judged").strip().lower()
            _scoped_chain = ("off" if _revision_policy == "off"
                             else ("on-with-both-judged"
                                   if _revision_policy == "on-with-both-judged" else "on"))
            args.revision_audit = _scoped_chain
            args.revision_audit_chain = _scoped_chain
            if _scoped_chain != "off":
                forced.append(f"revision audit {_scoped_chain} (mandatory concern-scoped "
                              "post-write verification)")
            else:
                forced.append("revision audit OFF (operator --no-revision-audit; the scoped "
                              "round is recorded as a named gap)")
            # The scoped review is formatting/writing only: a full discovery
            # probe would freeze X-9xx rows the reviser is asked to resolve,
            # although they are not traceable to a reviewer concern.
            if str(getattr(args, "cold_start_review", COLD_START_REVIEW_DEFAULT)).lower() != "off":
                forced.append("cold-start review off (scoped edits are driven by the concerns)")
            args.cold_start_review = "off"
            if str(getattr(args, "review_split", "off") or "off").strip().lower() != "off":
                forced.append("review_split=off (a scoped revision runs the concerns review, "
                              "not the split guided review)")
            args.review_split = "off"
            print(f"[setup] revision mode {revision_mode} (option {info['option']}): "
                  f"{info['label']}")
            for f in forced:
                print(f"[setup]   forced by the mode: {f}")
        else:
            print(f"[setup] revision mode {revision_mode} (option {info['option']}): "
                  f"{info['label']}; rewrites stay "
                  f"{'allowed' if info['rewrites'] else 'forbidden'}")
    _explicit_scope = getattr(args, "review_scope", None)
    review_scope_raw = (_explicit_scope if _explicit_scope is not None
                        else DEFAULTS["review_scope"])
    if not isinstance(review_scope_raw, (list, tuple)):
        review_scope_raw = [x.strip() for x in str(review_scope_raw).split(",") if x.strip()]
    review_scope = [str(x).strip().lower() for x in review_scope_raw if str(x).strip()]
    if not review_scope:
        if _explicit_scope is not None:
            # An explicit `--review-scope ","` (or whitespace) parsed to no
            # entries; substituting the default silently accepted a typo.
            die(f"--review-scope {getattr(args, 'review_scope', None)!r} names no entries; "
                f"pass one or more of {'|'.join(REVIEW_SCOPE_VALUES)}", code=2)
        review_scope = ["full"]
    if len(review_scope) < rounds:
        review_scope = (review_scope
                        + [review_scope[-1]] * (rounds - len(review_scope)))
    review_scope = review_scope[:rounds]
    if round_indices:
        review_scope = [ROUND_SCHEDULE[i - 1]["review_scope"] for i in round_indices]
    if scoped_mode_restore is not None:
        # The plan this mode replaces: save the operator's champion-select and
        # review scope alongside the three audit policies, so leaving the mode
        # restores them instead of silently falling back to the defaults (F09).
        scoped_mode_restore["champion_select"] = str(
            getattr(args, "champion_select", None) or DEFAULT_CHAMPION_SELECT)
        scoped_mode_restore["review_scope"] = list(
            scoped_mode_restore.get("review_scope") or review_scope)
    # THE GUIDED REVIEW'S POLICY (`--no-guided-review`). The flag removes the
    # round's general checklist pass and leaves the COLD-START review alone as the finding
    # source, so the combinations that would leave the round with no source at
    # all are refused HERE, before a root is built:
    #   * a concern-scoped revision already replaces the guided review;
    #   * a split review is two guided-review sessions;
    #   * --cold-start-review off means literally nothing produces findings;
    #   * a polish round reviews the surface only, and it is a guided review.
    if str(getattr(args, "guided_review", GUIDED_REVIEW_DEFAULT)).lower() == "off":
        if scoped_mode_restore is not None:
            die("--no-guided-review cannot be combined with a concern-scoped revision "
                "mode: that mode replaces the guided review with the concerns ledger, so "
                "the round would have no finding source at all", code=2)
        if str(getattr(args, "review_split", "off") or "off").lower() != "off":
            die("--no-guided-review cannot be combined with --review-split: the split runs "
                "two guided-review sessions and this round runs none", code=2)
        if str(getattr(args, "cold_start_review", COLD_START_REVIEW_DEFAULT)).lower() == "off":
            # BOTH review sources are off. There is no finding source, so the
            # round stages NO review, NO review-audit and NO revision arm; only
            # rewrite and integration candidates compete. The missing revision
            # pipeline is a recorded named gap and the round is never "clean".
            if not any(int(w) > 0 for w in rewrites):
                die("--no-guided-review with --no-cold-start-review stages no revision arm, "
                    "so at least one rewrite arm must compete: raise --rewrites (or keep one "
                    "review source on)", code=2)
            revises = [0] * len(revises)
            print("[setup] both review sources are OFF (--no-guided-review "
                  "--no-cold-start-review): NO revision pipeline is planned; rewrite and "
                  "integration candidates compete without a review. The round is a recorded "
                  "NAMED GAP and is never reported clean.")
        else:
            if any(s in REVIEW_SCOPE_VALUES and s != "full" for s in review_scope):
                die("--no-guided-review needs a full-scope round: --review-scope selects WHICH "
                    f"guided checks run, and no guided review runs here (got {review_scope})",
                    code=2)
            if any(int(n) == 0 for n in revises):
                # All review/cold-start entries live inside `if n:` in
                # `round_run_plan`: a round with no revision arm plans no review
                # at all, so the flag's promise ("the cold-start review runs
                # alone") would be false and the round would carry no finding
                # source (F06).
                die("--no-guided-review needs at least one revision arm in every round: with "
                    f"--revises {','.join(str(n) for n in revises)} no review session is "
                    "planned, so the cold-start review would not run either. Raise "
                    "--revises, or drop --no-guided-review", code=2)
        if bool(JOURNAL_MODES.get(revision_mode, {}).get("feedback")):
            die("--no-guided-review cannot be combined with a revision mode that consumes an "
                "editors'/reviewers' decision letter: the guided review is the session that "
                "reconciles every concern, so skipping it would leave the letter unanswered",
                code=2)
    bad_scope = [x for x in review_scope if x not in REVIEW_SCOPE_VALUES]
    if bad_scope:
        die(f"--review-scope entries must be one of {'|'.join(REVIEW_SCOPE_VALUES)}, "
            f"got {bad_scope}", code=2)
    # The integrator mask addresses the pool with one bit per member; a pool that
    # outgrew the 32-bit mask cannot be expressed, and silently dropping the
    # higher members' integrations would change the field without saying so.
    # Compute the member count ARITHMETICALLY: building the list to measure it
    # allocated one string per requested member before the bound was known (F18).
    for i, (m, n) in enumerate(zip(rewrites, revises), 1):
        _members = 1 + int(m) + int(n)
        if _members > INTEGRATOR_BITS:
            die(f"round {i} has {_members} pool member(s) (a1 + M={m} rewrites "
                f"+ N={n} revisions), more than the {INTEGRATOR_BITS} bits of --integrators; "
                f"lower --rewrites/--revises for that round", code=2)
    for i, (m, n) in enumerate(zip(rewrites, revises), 1):
        if m + n < 1:
            die(f"round {i} would have no candidate at all: --rewrites and --revises must not "
                f"both be 0 for a round (round {i}: rewrites={m}, revises={n})", code=2)
    # The no-judge modes promote ONE named version per round; validate the whole
    # plan at setup instead of discovering an impossible round after paying for
    # the earlier sessions.
    _csel = str(getattr(args, "champion_select", None) or DEFAULT_CHAMPION_SELECT)
    if _csel in ("revise", "integrate"):
        if JOURNAL_MODES[revision_mode]["scoped"] and _csel == "integrate":
            die(f"--champion-select integrate has no meaning in revision mode "
                f"{revision_mode!r}: a concern-scoped revision already promotes its single "
                f"revised candidate and runs no integration arm", code=2)
        _explicit_masks = getattr(args, "integrators", None) is not None
        _enabled_arms = []
        for _i, (_m, _n, _mask) in enumerate(
                zip(rewrites, revises, integrators), 1):
            if _n != 1:
                die(f"--champion-select {_csel} needs exactly ONE revise arm in every round, "
                    f"but round {_i} plans N={_n}; use --revises 1", code=2)
            if _csel == "integrate":
                _arm = _m + 2
                if not ((_mask >> (_arm - 1)) & 1):
                    if _explicit_masks:
                        die(f"--champion-select integrate promotes '{integrate_vid(_arm)}' in "
                            f"round {_i} (the integration of a2), but its integrator mask "
                            f"0x{_mask:X} does not plan that arm. Set bit {_arm - 1} "
                            f"(0x{1 << (_arm - 1):X}) for round {_i}", code=2)
                    # No explicit mask: the mode's whole point is that integration
                    # arm, so enable exactly that bit (never a whole-pool
                    # rewrite of the operator's schedule) and say so.
                    _mask |= 1 << (_arm - 1)
                    integrators[_i - 1] = _mask
                    _enabled_arms.append((_i, integrate_vid(_arm), _mask))
        if _enabled_arms:
            print("[setup] champion selection: integrate enables the promoted integration "
                  "arm because --integrators was not given: "
                  + ", ".join(f"round {i} -> {vid} (mask 0x{mask:X})"
                              for i, vid, mask in _enabled_arms))
    if not str(getattr(args, "source", "") or "").strip():
        # Already refused at the top of cmd_setup, before any venue work; kept as
        # an assertion because this function is long and every caller of
        # `source` below assumes it is set.
        die("--source must name a non-empty directory: an empty value resolves to the current "
            "working directory and would copy the whole tree (including .git) as the pristine "
            "corpus", code=2)
    source = Path(os.path.expanduser(str(args.source))).resolve()
    if not source.is_dir():
        die(f"--source directory not found: {source}", code=2)
    # A pipeline ROOT or a repository checkout is not a manuscript source: the
    # copy would freeze state.json (including the judge salt, prior scores and
    # agent transcripts), runs/, reports/ and the implementation into
    # `non-revised/`, where later judge views and corpus copies read them as
    # package content (F02). Refuse structurally, before anything is created.
    # `state.json` alone is not required: an interrupted/partial root can carry
    # the config + run registry before its state file is written, and copying
    # that machinery into the pristine corpus is the same F02 harm (R04).
    _is_pipeline_root = ((source / "state.json").is_file()
                         or (source / "pipeline_config.json").is_file())
    _is_checkout = ((source / "paper_pipeline_parts").is_dir()
                    and ((source / DRIVER_BASENAME).is_file()
                         or (source / LEGACY_DRIVER_BASENAME).is_file()))
    if _is_pipeline_root or _is_checkout:
        _kind = "pipeline root" if _is_pipeline_root else "repository checkout"
        die(f"--source is a {_kind}, not a manuscript source: {source}\n"
            f"       Point it at the authored package (the `non-revised/` content), "
            f"never at the root or the checkout that runs the pipeline.", code=2)
    # A setup interrupted BEFORE the config write (runs/ and reports/ exist from
    # line ~1590, pipeline_config.json is written later) has neither state.json
    # nor pipeline_config.json, so the checks above miss it. Its registry and
    # transcripts would be copied into the blinded pristine corpus. These names
    # are pipeline-private (none is a documented manuscript area), so a source
    # carrying one is a partial/complete ROOT, not a manuscript package.
    _pipeline_private = [name for name in ("runs", "reports", PIN_DIRNAME, "_cache")
                         if (source / name).is_dir()]
    if _pipeline_private:
        die(f"--source carries pipeline registry director(ies) "
            f"{', '.join(_pipeline_private)}: it is an interrupted/full pipeline root, "
            f"not a manuscript source. Point --source at the authored package (the "
            f"`non-revised/` content), never at the root.", code=2)
    _legacy = legacy_input_area_problems(source)
    if _legacy:
        die("--source uses a removed input-area spelling:\n  - " + "\n  - ".join(_legacy)
            + "\n       Rename the directory once, then run setup again; the pipeline does not "
              "resolve legacy aliases.", code=2)
    # A source carrying BOTH spellings of a feedback area is ambiguous. Refuse it
    # HERE, before the root is created and before copytree, so a failed setup
    # leaves no partial root and no source copy behind. The post-copy migration
    # keeps the same refusal as a defensive guard.
    for _legacy_fb, _canonical_fb in LEGACY_FEEDBACK_AREA_NAMES:
        if (source / _legacy_fb).exists() and (source / _canonical_fb).exists():
            die(f"--source carries BOTH {_legacy_fb}/ and {_canonical_fb}/; keep one "
                f"feedback area (the canonical {_canonical_fb}/) and re-run setup", code=2)
    # Count only what the copy actually carries: `_ignore_symlinks` skips every
    # symlink (except a canonical evidence link), but `p.is_file()` followed the
    # link, so a source made only of symlinked documents passed this check and
    # produced a root with an EMPTY pristine corpus.
    def _canonical_source_link(p: Path):
        """The run root owning a top-level evidence link in --source, or None.

        `is_canonical_evidence_link` proves containment against the root that
        OWNS the copy. The NEW root does not exist yet (mkdir runs later), so
        passing it could never succeed; the owner is derived from the link's
        TARGET instead -- a link is accepted only when it points at an existing
        run root's `<root>/non-revised/<area>` store, and the copy is
        materialized into the new root's pristine tree.
        """
        try:
            name = p.name
            legacy = name in (RAW_DATA_SOURCE_LEGACY_DIR,
                              *(legacy for legacy, _canonical
                                in LEGACY_FEEDBACK_AREA_NAMES))
            if not p.is_symlink() or not (is_evidence_rel(name) or legacy):
                return None
            target = p.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        if not target.is_dir():
            return None
        owner = _enclosing_run_root(target)
        if owner is None:
            return None
        if not legacy and is_canonical_evidence_link(p, owner):
            return owner
        if legacy:
            # The pre-rename spellings are migrated after the copy, so setup is
            # the ONE place that must still recognize them. An old root keeps
            # `non_revised/` rather than the canonical `non-revised/`, and its
            # valid `non_revised/raw_data` or feedback store must not be dropped
            # as a foreign link (F09).
            for pristine_name in (PRISTINE_DIR, PRISTINE_LEGACY_DIR):
                try:
                    if (owner / pristine_name / name).resolve(strict=True) == target \
                            and is_within(target, owner):
                        return owner
                except (OSError, RuntimeError):
                    continue
        return None

    def _copyable(p: Path) -> bool:
        # A file INSIDE a symlinked directory is not copyable: `_ignore_symlinks`
        # skips the link itself, so counting the followed contents let a
        # symlinked `llm-review-feedback/` pass the non-empty preflight and
        # produce an EMPTY required area (F03).
        try:
            rel = p.relative_to(source)
        except ValueError:
            return False
        current = source
        for part in rel.parts[:-1]:
            current = current / part
            if current.is_symlink():
                return False
        if not p.is_file():
            return False
        if not p.is_symlink():
            return True
        try:
            return _canonical_source_link(p) is not None
        except (OSError, RuntimeError):
            return False

    files = [p for p in source.rglob("*") if _copyable(p)]
    # A source may be nothing but the canonical evidence links: setup
    # materializes those, so count them as content instead of refusing the
    # only layout the refusal message recommends.
    _canonical_links = [p for p in source.iterdir()
                        if p.is_dir() and _canonical_source_link(p) is not None]
    if not files and not _canonical_links:
        _links = [str(p) for p in source.rglob("*") if p.is_symlink()]
        if _links:
            die(f"--source contains only symlink(s), which setup never copies: "
                f"{', '.join(_links[:5])}{' ...' if len(_links) > 5 else ''}\n"
                f"       Point --source at the real files, or at a link to an existing "
                f"root's canonical <root>/non-revised/<area> evidence store.", code=2)
        die(f"--source directory is empty: {source}", code=2)
    if JOURNAL_MODES[revision_mode]["feedback"]:
        # The evidence the whole mode rests on must exist BEFORE a root is
        # created: a journal mode with no feedback file would run the scoped
        # stages against nothing.
        if revision_mode != JOURNAL_MODE_LLM:
            _resolved_feedback = []
            for item in journal_feedback:
                q = Path(item).expanduser()
                if not q.is_absolute():
                    # The help says a relative --journal-feedback path is
                    # resolved against --root. The old root_exists fallback
                    # silently consumed a same-named cwd file on a fresh root
                    # (F138).
                    q = Path(args.root).resolve() / q
                if not q.is_file():
                    die(f"--journal-feedback {item!r} does not exist (looked for {q}).", code=2)
                _resolved_feedback.append(str(q.resolve()))
            # Store the RESOLVED paths: the later runtime lookup is root-then-cwd,
            # so a relative spelling could silently read a same-named cwd file.
            journal_feedback = _resolved_feedback
        # `setup` migrates a legacy feedback area after the copy, so the
        # preflight must see BOTH spellings or a documented legacy source is
        # rejected in the one mode that consumes exactly that area.
        llm_hits = []
        for _name in (LLM_FEEDBACK_DIR, LLM_FEEDBACK_LEGACY_DIR):
            llm_dir = source / _name
            if llm_dir.is_dir():
                llm_hits.extend(p for p in sorted(llm_dir.rglob("*")) if _copyable(p))
        if revision_mode == JOURNAL_MODE_LLM:
            if not llm_hits:
                die(f"revision mode {JOURNAL_MODE_LLM!r} needs a NON-EMPTY "
                    f"{LLM_FEEDBACK_DIR}/ area in --source; it is missing or empty. Add the "
                    f"false-positive-filtered LLM review, or pass an explicit "
                    f"--revision-mode continue.", code=2)
            print(f"[setup] LLM review feedback:   {len(llm_hits)} file(s) under "
                  f"{LLM_FEEDBACK_DIR}/ (false positives pre-filtered) drive the concern "
                  f"ledger; no journal decision letter is read.")
        elif not journal_feedback:
            hits = [p for p in files if setup_feedback_candidate(p, source)]
            if hits:
                print(f"[setup] journal feedback auto-detected in --source: "
                      + ", ".join(sorted(p.name for p in hits)[:4])
                      + (" +%d more" % (len(hits) - 4) if len(hits) > 4 else ""))
            elif llm_hits:
                print(f"[setup] journal feedback: no human decision letter was found, but "
                      f"--source carries {LLM_FEEDBACK_DIR}/ with {len(llm_hits)} file(s), "
                      f"already filtered for false positives; the journal stages will use it.")
            else:
                print(f"[setup] WARNING: revision mode {revision_mode!r} needs the editors'/"
                      f"reviewers' feedback, and no feedback-named file was found in --source "
                      f"(looked for feedback/referee/reviewer/editor/decision in the file "
                      f"names). Add it to the corpus (typically raw-data/), or name it with "
                      f"`setup --journal-feedback FILE`; the first `run` will refuse without it.")
    if any(p.is_dir() and p.name == REVISED_DIR for p in source.rglob("*")):
        print("WARNING: --source contains a 'revised' directory already; the source should be the "
              "pristine 'non-revised' corpus. Continuing anyway.")
    # A source whose canonical `raw-data` entry blocks the legacy `raw_data/`
    # area is refused by the migration after the root has already been created
    # and copied, which left a partial root behind (F02/F13). Refuse it here,
    # before anything is created -- for a second DIRECTORY and for a regular
    # file/symlink with the canonical name.
    try:
        _legacy_raw_area = ((source / RAW_DATA_SOURCE_LEGACY_DIR).is_dir()
                            or ((source / RAW_DATA_SOURCE_LEGACY_DIR).is_symlink()
                                and (source / RAW_DATA_SOURCE_LEGACY_DIR).resolve().is_dir()))
        _canonical_raw = source / RAW_DATA_DIR
        _canonical_raw_is_dir = (_canonical_raw.is_dir()
                                 or (_canonical_raw.is_symlink()
                                     and _canonical_raw.resolve().is_dir()))
        _canonical_raw_present = (_canonical_raw.exists()
                                  or _canonical_raw.is_symlink())
    except OSError:
        _legacy_raw_area = False
        _canonical_raw_is_dir = False
        _canonical_raw_present = False
    if _legacy_raw_area and _canonical_raw_is_dir:
        die(f"--source carries BOTH {RAW_DATA_SOURCE_LEGACY_DIR}/ and {RAW_DATA_DIR}/; "
            f"keep one raw-data area (the canonical {RAW_DATA_DIR}/) and re-run setup",
            code=2)
    if _legacy_raw_area and _canonical_raw_present:
        die(f"--source carries a non-directory {RAW_DATA_DIR} beside "
            f"{RAW_DATA_SOURCE_LEGACY_DIR}/: the canonical evidence area cannot be created. "
            f"Rename/remove the {RAW_DATA_DIR} file and re-run so the legacy area migrates.",
            code=2)
    # A regular file at ANY documented source-area name can never become the
    # guaranteed directory: `ensure_source_area_dirs` skips an existing
    # entry, so setup exited 0 with `figures` a file (F27). Refuse before the
    # root is created, for every area, not only raw-data beside a legacy one.
    for _area in SOURCE_AREA_NAMES:
        _area_path = source / _area
        try:
            _present = _area_path.exists() or _area_path.is_symlink()
            _is_dir = _area_path.is_dir()
        except OSError:
            _present, _is_dir = False, False
        if _present and not _is_dir:
            die(f"--source carries a non-directory {_area}: the documented source area "
                f"cannot be created. Rename/remove that file and re-run setup.", code=2)
    # The LEGACY spellings are migrated after the copy, not created: a regular
    # file at one of those names is copied as ordinary pristine content while
    # the canonical area is created EMPTY beside it, so the evidence becomes
    # ambiguous manuscript text. Refuse it before anything is created.
    for _area in (RAW_DATA_SOURCE_LEGACY_DIR,
                  *(legacy for legacy, _canonical in LEGACY_FEEDBACK_AREA_NAMES)):
        _area_path = source / _area
        try:
            _present = _area_path.exists() or _area_path.is_symlink()
            _is_dir = _area_path.is_dir()
        except OSError:
            _present, _is_dir = False, False
        if _present and not _is_dir:
            die(f"--source carries a non-directory legacy {_area}: only a directory "
                f"(or a link to one) can be migrated to its canonical source area. "
                f"Rename/remove that file and re-run setup.", code=2)
    root = Path(args.root).resolve()
    marker = root / SETUP_MARKER
    if root.exists() and not root.is_dir():
        # `--root typo.txt` exists and is a FILE: `any(root.iterdir())` raised
        # NotADirectoryError mid-setup instead of the clean refusal every other
        # unusable root gets.
        die(f"--root exists and is a FILE, not a directory: {root} "
            f"(choose a fresh --root or delete it)", code=2)
    if is_within(root, source) or is_within(source, root):
        # Checked BEFORE the interrupted-setup branch below: deleting an
        # interrupted root that CONTAINS --source destroyed the operator's
        # corpus and only then refused the command as nested (F213).
        die("--root and --source must not be nested inside each other", code=2)
    try:
        _root_nonempty = root.exists() and any(root.iterdir())
    except OSError as _root_exc:
        # An unreadable --root (stat succeeds, listing does not) escaped as a
        # PermissionError traceback instead of the clean refusal every other
        # unusable root gets (F11).
        die(f"--root exists but cannot be read: {root} "
            f"({type(_root_exc).__name__}: {_root_exc}); choose a readable --root",
            code=2)
    if _root_nonempty:
        # A root this pipeline created and never finished (the marker is written
        # before the first copy and removed only once state.json exists) is
        # disposable: a setup that hit a transient I/O error while hashing or
        # scanning the fresh copy used to leave it behind, and the operator then
        # had to delete it by hand before re-running the same command.
        if ((marker.is_file() or (root / SETUP_OWNER).is_file())
                and not (root / "state.json").is_file()
                and _interrupted_setup_marker(root, marker)):
            print(f"[setup] {root} holds an INTERRUPTED setup (see {SETUP_MARKER}, no "
                  f"state.json yet); starting over from the source")
            rmtree_force(root)
        else:
            die(f"--root exists and is not empty: {root} (choose a fresh --root or delete it)",
                code=2)
    if is_within(root, source) or is_within(source, root):
        die("--root and --source must not be nested inside each other", code=2)
    # A new root must not freeze an OLD ROOT's pipeline snapshot by accident
    # (2026-10-15) -- checked BEFORE anything is created, so a refused setup
    # leaves the filesystem exactly as it found it. This is structural, not a
    # file marker: the script that is running lives directly inside another
    # pipeline root, so what would be frozen into the new root is THAT root's
    # copy, not the tree the operator maintains. The operator's own report
    # reached us through exactly this path, and the new root then ran two-day-old
    # code for every later command (see `frozen_snapshot_root`). Re-running the
    # same command from the origin tree is the fix; `--pipeline-snapshot-ok`
    # records the deliberate exception.
    _ident = pipeline_identity()
    _snap = frozen_snapshot_root(_ident.get("path"))
    if _snap and not bool(getattr(args, "pipeline_snapshot_ok", False)):
        _origin = _snap.get("origin_path") or ""
        _hint = (f"run THAT file instead:\n    python3 {_origin} setup ..."
                 if _origin and Path(_origin).is_file() else
                 "run the `paper_refine_pipeline.py` of the tree you actually maintain")
        die("this command would freeze another root's PIPELINE SNAPSHOT into the new root:\n"
            f"    running now : {_snap['script']}\n"
            f"    snapshot of : {_snap['root']} (frozen {_snap.get('frozen_at') or 'date unknown'}"
            + (f", frozen from {_origin}" if _origin else "") + ")\n"
            f"    origin code : " + (f"differs ({str(_snap.get('origin_digest'))[:16]}... vs "
                                    f"{str(_snap.get('digest'))[:16]}...)"
                                    if _snap.get("origin_differs") else
                                    "matches the snapshot (or cannot be read)")
            + f"\nEvery later `run` in the new root executes the frozen copy, so fixes committed "
              f"since the snapshot would never run (the 2026-10-15 neohet-12to13 root was set up "
              f"this way and silently re-found defects the origin tree had already closed). "
              f"{_hint}\nPass --pipeline-snapshot-ok only when freezing this exact snapshot is "
              f"what you intend.", code=2)
    _pipeline_state = dict(_ident)
    # The freeze INSTANT, not the maintained file's mtime: copy2 preserves the
    # source mtime, so reporting that as "frozen at" named the wrong event
    # (F191).
    _pipeline_state["frozen_at"] = utcnow()
    if _snap and _snap.get("origin_path"):
        _pipeline_state.update(snapshot_of=_snap.get("root"),
                               snapshot_origin=_snap.get("origin_path"))
    script = Path(__file__).resolve()
    missing_assets = _missing_bundle_assets(script.parent)
    if missing_assets:
        die(f"setup: the running tree is missing {', '.join(missing_assets)} "
            f"beside {script.name}; refusing to freeze an incomplete bundle")

    try:
        root.mkdir(parents=True, exist_ok=True)
        _write_setup_marker(root, marker)
    except OSError as e:
        # The same unusable-root class the FILE check above refuses: a --root
        # whose PARENT is a file (`--root typo.txt/new`) reached mkdir and died
        # in a NotADirectoryError traceback instead of the clean refusal every
        # other bad root gets (and the marker write can fail on a read-only
        # mount). Nothing has been created at this point.
        # Emit the documented ROOT_UNUSABLE diagnostic at this, its one creation
        # site, so the operator's recovery path is observable (F101).
        record_recovery(
            "ROOT_UNUSABLE", "setup root",
            f"cannot create the root directory {root}: {type(e).__name__}: {e}",
            recovery_action="do not create or modify the root; keep the recovery report in "
            "the documented fallback and report its location",
            outcome="degraded", affected_outputs=[str(root)], human_review=True,
            failure=f"{type(e).__name__}: {e}")
        die(f"cannot create the root directory {root}: {type(e).__name__}: {e}")
    ctx = Ctx(root)
    ctx.runs_dir.mkdir(parents=True, exist_ok=True)
    ctx.reports_dir.mkdir(parents=True, exist_ok=True)
    # From here on the root exists: keep this invocation's console in it (the
    # run log the operator asked for, next to the reports it produces).
    begin_run_log("setup", root, sys.argv)
    # The pipeline frozen into the root is the one RUNNING now; when the
    # operator deliberately froze another root's snapshot, its provenance
    # travels with it (see the guard above and `root_pipeline_staleness`).
    ctx.state["pipeline"] = dict(_pipeline_state)
    # The shared runtime is part of the executed stack: the driver is the
    # paper-refine code, `agent-common` decides the model route, the retry
    # ladder and the recovery journal.  A root that cannot name the runtime it
    # froze cannot be reproduced, and until this key existed no artifact did.
    # Computed here for the operator line below; the registry is rebuilt from
    # scratch later in setup, so the record itself is added to THAT dict.
    _runtime_identity = _agent_common_identity()
    if _snap:
        print(f"[setup] WARNING: freezing a PIPELINE SNAPSHOT from {_snap['root']} "
              f"({_snap.get('frozen_at') or 'date unknown'}) although the origin tree "
              f"{_snap.get('origin_path') or '(unknown)'} differs -- every later `run` in "
              f"this root executes THIS copy, and fixes committed to the origin tree are "
              f"NOT in it.")
    print(f"[setup] pipeline:                {Path(_ident['path']).name} v{_ident['version']} "
          f"sha256 {_ident['sha256'][:16]}... from {Path(_ident['path']).parent}  (THIS copy is "
          f"frozen into the root and is what every later `run` executes)")
    print(
        f"[setup] shared runtime:          agent-common "
        f"{_runtime_identity.get('version') or 'unknown'} "
        f"({(_runtime_identity.get('commit') or 'unknown')[:12]}) "
        f"source={_runtime_identity.get('source') or 'unknown'}"
    )
    print(f"[setup] copying {len(files)} file(s) from {source} -> {ctx.pristine}")
    _skipped_links = []
    _skipped_scratch = []
    _source_root = Path(source).resolve()

    def _ignore_symlinks(_dir, names):
        out = []
        # A top-level evidence area may legitimately be a link to the canonical
        # `<root>/non-revised/<area>` store; setup materializes that one because
        # the pipeline's own input manifests must see the evidence. A link that
        # is merely NAMED `raw-data` is not evidence: its target may be any local
        # directory or file, so it is skipped like every other link (including
        # links nested inside an evidence area).
        at_source_root = Path(_dir).resolve() == _source_root
        # VCS metadata, bytecode caches and dependency scratch are not corpus
        # content. A source directory that is itself a checkout carried them
        # into non-revised/ and every later digest (F228). `build/` and `dist/`
        # are NOT in this set: a manuscript package may legitimately ship
        # `build/supp.txt`, and silently dropping it lost evidence from the
        # frozen corpus, the manifest and every digest. A skipped directory is
        # named so the loss is visible.
        _scratch = {".git", "__pycache__", ".pytest_cache", ".mypy_cache",
                    ".ruff_cache", ".venv", "venv", "node_modules"}
        for name in names:
            path = Path(_dir) / name
            if name in _scratch or name.endswith(".egg-info"):
                _skipped_scratch.append(os.path.join(_dir, name))
                out.append(name)
                continue
            if os.path.islink(path):
                canonical = (at_source_root
                             and (is_evidence_rel(name)
                                  or name in (RAW_DATA_SOURCE_LEGACY_DIR,
                                              *(legacy for legacy, _canonical
                                                in LEGACY_FEEDBACK_AREA_NAMES)))
                             and _canonical_source_link(path) is not None)
                if not canonical:
                    _skipped_links.append(os.path.join(_dir, name))
                    out.append(name)
        return out

    try:
        shutil.copytree(source, ctx.pristine, ignore=_ignore_symlinks)
    except (OSError, shutil.Error) as e:
        # An unreadable/disappearing source file raised a raw shutil.Error
        # traceback out of setup and left the marker plus a partial
        # non-revised/ behind (F150). The root was created by THIS invocation
        # and carries no state.json, so remove it and report the source problem
        # the way every other bad input is reported: a named usage error.
        if not rmtree_force(root, ignore_errors=True):
            print(f"[setup] WARNING: could not remove the partial root {root}", file=sys.stderr)
        die(f"could not copy the source {source} into the root: {e}", code=2)
    # `copytree` preserves the source directory's mode. A read-only source
    # (0555) therefore produced a read-only pristine root, and every documented
    # area/marker/guideline write was swallowed as a warning while setup exited
    # 0 (F04). The root is OUR copy, not the operator's source: make its top
    # level writable so the guaranteed layout can actually be created.
    try:
        _pst = ctx.pristine.stat()
        _want = stat.S_IMODE(_pst.st_mode) | stat.S_IWUSR | stat.S_IXUSR
        if stat.S_IMODE(_pst.st_mode) != _want:
            os.chmod(ctx.pristine, _want)
    except OSError as e:
        print(f"[setup] WARNING: could not make {ctx.pristine} writable ({e}); the "
              f"documented source layout may be incomplete", file=sys.stderr)
    # The operator-source contract is "the bytes `--source` carried at setup".
    # Snapshot the copy BEFORE the setup-only raw_data/ -> raw-data/ migration
    # rewrites its names and text; recording it afterwards made every
    # from-setup-source redline compare the operator's tree against a DIFFERENT
    # (migrated) tree and claim the operator had changed it (F11).
    source_manifest_raw = hash_manifest(ctx.pristine)
    source_state_excluded = _move_source_state_bookkeeping(ctx)
    if source_state_excluded:
        print(f"[setup] source state files:      moved {len(source_state_excluded)} "
              f"bookkeeping file(s) out of {PRISTINE_DIR}/ into "
              f"reports/{SOURCE_EXCLUDED_DIRNAME}/")
    _raw_mig = migrate_legacy_raw_data_area(ctx)
    report_raw_data_migration(_raw_mig, "setup")
    _fb_mig = migrate_legacy_feedback_areas(ctx)
    report_feedback_area_migration(_fb_mig, "setup")
    # The documented source areas (empty directories, no marker files)
    # are guaranteed before anything copies the package: every working_original,
    # sandbox and version corpus then carries the same layout. Created AFTER
    # `source_manifest_raw`, so the operator-source comparison still describes
    # the operator's own bytes.
    ensure_source_area_dirs(ctx)
    _mapped_feedback = []
    # Only a mode that reads a journal letter freezes it. A no-feedback mode
    # (continue/init) or llm (feedback area only) documents the flag as
    # ignored, and an unreadable stale path must not crash after the root was
    # built (F214).
    if JOURNAL_MODES[revision_mode]["feedback"] and revision_mode != JOURNAL_MODE_LLM:
        for _item in journal_feedback:
            _q = Path(_item)
            try:
                _rel = _q.resolve().relative_to(_source_root)
            except (OSError, ValueError):
                # The letter is outside --source: freeze it into the root instead of
                # storing an absolute path that can change/delete the input later.
                _mapped_feedback.append(_freeze_journal_feedback(root, _q))
            else:
                if (ctx.pristine / _rel).is_file():
                    _mapped_feedback.append((ctx.pristine / _rel).relative_to(root).as_posix())
                else:
                    # The relative name was SKIPPED by the copy filter (a link,
                    # VCS/cache directory): storing it recorded a path that does
                    # not exist, so the root could never run. Freeze the letter
                    # itself instead.
                    _mapped_feedback.append(_freeze_journal_feedback(root, _q))
    journal_feedback = _mapped_feedback
    if _skipped_scratch:
        print(f"[setup] WARNING: skipped {len(_skipped_scratch)} VCS/cache/dependency "
              f"director(y/ies) in --source (not package content): "
              + ", ".join(sorted(_skipped_scratch)[:5])
              + (" ..." if len(_skipped_scratch) > 5 else ""))
    if _skipped_links:
        print(f"[setup] WARNING: skipped {len(_skipped_links)} symlink(s) in --source "
              f"(a link is not package content and its target may be outside the package): "
              + ", ".join(sorted(_skipped_links)[:5])
              + (" ..." if len(_skipped_links) > 5 else ""))
    _protected = 0
    for _name in evidence_areas_of(ctx.pristine):
        # The root's canonical evidence areas are read-only: sandboxes SYMLINK
        # them (see ensure_pristine_input), so a write through a link fails at
        # the filesystem level instead of corrupting every sandbox's evidence.
        _protected += make_tree_readonly(ctx.pristine / _name)
    if _protected:
        print(f"[setup] read-only evidence: {_protected} entr(y/ies) chmod-protected under "
              f"{ctx.pristine.name}/; stage sandboxes will symlink them instead of copying")
    # The checkout's `venue_profiles/` is the canonical store; setup copies it
    # into the root (Rule 11), so filling the SELECTED profile's missing declared
    # official templates HERE makes both the repository's store and the new
    # root's copy complete.  Only the declared URLs are fetched (nothing is
    # guessed), and a failed download warns instead of turning an otherwise
    # usable setup into a refusal.  `--fetch-templates` forces a re-download.
    _template_cache = (Path(os.environ.get("XDG_CACHE_HOME")
                            or (Path.home() / ".cache"))
                       / "paper-refine" / "venue-templates")
    _template_refresh = bool(getattr(args, "fetch_templates", False))
    _template_autofetch = (str(os.environ.get("PAPER_TEMPLATE_AUTOFETCH", "1"))
                           .strip().lower() not in ("0", "off", "false", "no",
                                                    "disable", "disabled"))
    _repo_store = script.parent / VENUE_PROFILES_DIRNAME
    _repo_profile = _repo_store / f"{venue_profile.id}{VENUE_PROFILE_SUFFIX}"
    _template_urls = official_template_urls(venue_profile)
    if (_template_refresh or _template_autofetch) and not _template_urls:
        print("[setup] venue templates:         the profile declares no "
              "sources.word_templates/latex_templates URL")
    if ((_template_refresh or _template_autofetch)
            and _template_urls and _repo_store.is_dir()
            and not _repo_store.is_symlink() and _repo_profile.is_file()):
        try:
            _repo_fetched = fetch_official_templates(
                venue_profile.id, _repo_store, venue_profile,
                refresh=_template_refresh, cache_dir=_template_cache)
            print(f"[setup] venue templates:         {venue_profile.id}: "
                  f"{_repo_fetched.get('status')} "
                  f"({_repo_fetched.get('official_files', 0)} official file(s) in "
                  f"{_repo_store.name}/)")
            for _err in _repo_fetched.get("errors") or []:
                print(f"[setup] WARNING: official template fetch "
                      f"({venue_profile.id}): {_err}")
        except Exception as e:                                        # noqa: BLE001
            print(f"[setup] WARNING: official template fetch failed: "
                  f"{type(e).__name__}: {e}")
    _asset_dirs = _freeze_runtime_bundle(script.parent, root)
    if _asset_dirs:
        print(f"[setup] pipeline assets:         copied {', '.join(_asset_dirs)}/ "
              f"(the loaders execute the parts; the skills pack is read beside the driver)")
    # The venue profiles travelled with `copy_asset_dirs` above: they are a
    # frozen runtime asset in the module/asset manifest (Rule 11), so setup fails
    # on a copy error instead of warning and shipping a root whose `--list` and
    # profile precedence read a missing directory.
    _venue_root = root / VENUE_PROFILES_DIRNAME
    if _venue_root.is_dir():
        print(f"[setup] venue profiles:          frozen {VENUE_PROFILES_DIRNAME}/ "
              f"({len(list(_venue_root.glob('*.json')))} profile(s)) into the root and "
              f"recorded in the module manifest")
    if venue_profile_file:
        try:
            _dest = root / VENUE_PROFILES_DIRNAME / f"{venue_profile.id}{VENUE_PROFILE_SUFFIX}"
            _dest.parent.mkdir(parents=True, exist_ok=True)
            # Install the bytes that were VALIDATED, never re-open `pf`: a
            # symlink/concurrent writer could swap the file between the check
            # and this copy and the root would run unvalidated bytes.
            write_json_atomic(_dest, _pdata)
            print(f"[setup] venue profile:           installed {venue_profile.id!r} from "
                  f"{venue_profile_file} into {VENUE_PROFILES_DIRNAME}/ (the new root is "
                  f"self-contained)")
        except OSError as e:
            die(f"could not install --venue-profile {venue_profile_file!r} into {root}: {e}")
        # The installed file is part of the FROZEN bundle: record the manifest of
        # the root as it now stands. The captured `_pipeline_state` described the
        # maintained tree, so every later `status` reported the root's own
        # installed profile as tampering. `ctx.state["pipeline"]` is a shallow
        # copy of `_pipeline_state` and state is rebuilt later from the latter.
        _pipeline_modules = module_manifest(root)
        _pipeline_state["modules"] = _pipeline_modules
        if ctx.state.get("pipeline") is not None:
            ctx.state["pipeline"]["modules"] = _pipeline_modules
    if _built_store is not None:
        try:
            _binstalled = _install_built_venue_profile(
                root, {"id": venue_profile.id, "store": _built_store})
        except OSError as e:
            die(f"could not install the built venue profile {venue_profile.id!r} into "
                f"{root}: {e}")
        print(f"[setup] venue profile:           built {venue_profile.id!r} installed into "
              f"{VENUE_PROFILES_DIRNAME}/ ({', '.join(_binstalled) or 'profile'})")
        # The snapshot's provenance is the only audit trail for the authored
        # rules: point it at the INSTALLED file, not the temp store removed
        # immediately below.
        venue_profile.path = (root / VENUE_PROFILES_DIRNAME
                              / f"{venue_profile.id}{VENUE_PROFILE_SUFFIX}")
        _pipeline_modules = module_manifest(root)
        _pipeline_state["modules"] = _pipeline_modules
        if ctx.state.get("pipeline") is not None:
            ctx.state["pipeline"]["modules"] = _pipeline_modules
        shutil.rmtree(Path(_built_store), ignore_errors=True)
        _TEMP_PROFILE_BUILDS.discard(Path(_built_store))
    elif _shipped_match_path is not None:
        # The bundle freeze already copied the whole shipped store; verify the
        # MATCHED file is in the root and copy it if a partial source tree left
        # it out (the root must carry the profile it selected).
        _dest = root / VENUE_PROFILES_DIRNAME / _shipped_match_path.name
        if not _dest.is_file():
            _dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(_shipped_match_path, _dest)
        print(f"[setup] venue profile:           {VENUE_PROFILES_DIRNAME}/"
              f"{_shipped_match_path.name} carried into the root")
    # Normalize the pristine copy BEFORE the manifests/digests are recorded, so
    # the byte-identity checks, the round-1 base (a1) and every later pin all
    # refer to the SAME repaired text. This is the formatting analogue of the
    # document-recovery repair: the operator's --source directory is never
    # touched, and `--format-fix off` keeps the copy byte-identical instead.
    # A profile installed only in the root (`--venue-profile`, or one setup
    # AUTHORED) has no shipped counterpart to copy from.  Fetch its declared
    # templates into the root itself; the normal shipped profile was already
    # completed in the repository store BEFORE the freeze above and travelled
    # into the root with that copy.
    if ((_template_refresh or _template_autofetch)
            and _template_urls and not _repo_profile.is_file()):
        try:
            _fetched = fetch_official_templates(
                venue_profile.id, root / VENUE_PROFILES_DIRNAME, venue_profile,
                refresh=_template_refresh, cache_dir=_template_cache)
            print(f"[setup] venue templates:         {venue_profile.id}: "
                  f"{_fetched.get('status')} "
                  f"({_fetched.get('official_files', 0)} official file(s) in "
                  f"{VENUE_PROFILES_DIRNAME}/)")
            for _err in _fetched.get("errors") or []:
                print(f"[setup] WARNING: official template fetch "
                      f"({venue_profile.id}): {_err}")
        except Exception as e:                                        # noqa: BLE001
            print(f"[setup] WARNING: official template fetch failed: "
                  f"{type(e).__name__}: {e}")
    _venue_snapshot = venue_profile.to_dict()
    _venue_snapshot["origin"] = venue_profile.describe_origin()
    _venue_snapshot["recorded"] = utcnow()
    # A 1-judge round cannot resolve the repaired candidate the revision-audit
    # chain adds to the field (the two packages differ by a few characters, and
    # one re-attributed census row flips the champion key). RECORD the
    # resolution gap: rule 13 gives an explicit operator value precedence, so
    # this never refuses or silently raises the configured count. Computed
    # HERE, on the FINAL per-round list (the scoped modes truncate it above),
    # so the warning never names a round the plan dropped.
    _chain_on = (str(getattr(args, "revision_audit_chain",
                             "on-with-both-judged")
                     or "on-with-both-judged").strip().lower() != "off")
    _judge_gap = single_judge_resolution_gap(judges_list, _chain_on, revise_counts=revises)
    if _judge_gap:
        print(f"[setup] WARNING: {_judge_gap}")
    ctx.cfg = {"rounds": rounds, "judges": judges_list,
               "post_repair_judges": post_repair_judges,
               "source": str(source),
               # HOW the round champion is chosen: `judge` (the panel, default) or
               # the no-judge `revise`/`integrate` auto-promotion. A decided round
               # records the mode it actually used, so this key only plans future
               # rounds.
               "champion_select": str(getattr(args, "champion_select", None)
                                      or DEFAULT_CHAMPION_SELECT),
               # WHICH venue's rules this root enforces, which journal it is
               # going to, and the profile as it looked when it was selected:
               # every later stage reads these (see venue_profile_of), so a
               # root cannot silently drift to another venue's numbers.
               "venue": venue_profile.id, "journal": journal,
               # WHERE each value came from: operator flag, the source corpus'
               # paper-refine.config.json, the inference session, the explicit
               # PAPER_DEFAULT_VENUE hook, or the generic fallback.
               "venue_source": _venue_source or "operator",
               "journal_source": journal_source,
               "article_type": venue_profile.article_type_id,
               "article_type_source": article_type_source,
               "caption_limit_source": caption_limit_source,
               # WHICH file is the manuscript, the cover letter, the supplement
               # and which are attachments (`--document`, PAPER_DOCUMENTS, the
               # carried config, or the inference session). `items` hold the
               # document ROLE with the revision token removed.
               "documents": ({"manifest_version": 1,
                              "source": _doc_source or "unset",
                              "items": _doc_items} if _doc_items else {}),
               "documents_source": _doc_source or "unset",
               # The hand-off marker spellings the inference session actually SAW,
               # classified into the canonical vocabulary (`canonical` / `legacy` /
               # `other`). Advisory: the readers migrate a legacy marker on read,
               # and this record tells the author which files still carry it.
               "marker_variants": _marker_variants,
               "venue_profile": _venue_snapshot,
               "caption_limit": caption_limit, "zotero": zotero,
               "vs_original_rule": str(getattr(args, "vs_original_rule", VS_ORIGINAL_RULE)),
               # The RECORDED panel-resolution gap: a round that plans the
               # revision-audit chain with one judge session per version cannot
               # resolve the repaired candidate (see
               # `single_judge_resolution_gap`). Advisory only -- the operator's
               # --judges value is never overridden.
               "panel_resolution_gap": bool(_judge_gap),
               "stop_after_no_progress": _stop_k,
               "review_split": str(getattr(args, "review_split", "off") or "off"),
               "review_finding_filtering": str(
                   getattr(args, "audit", DEFAULT_REVIEW_FINDING_FILTERING)
                   or DEFAULT_REVIEW_FINDING_FILTERING),
               # The historical key is kept in step for readers of old roots.
               "audit": str(getattr(args, "audit", DEFAULT_REVIEW_FINDING_FILTERING)
                            or DEFAULT_REVIEW_FINDING_FILTERING),
               "champion_audit": write_audit_policy(None, args, "champion_audit"),
               # The REVISION AUDIT's recorded policy: "on-with-both-judged"
               # (default) audits the revised package and runs one bounded repair
               # when the plan is non-empty; "off" (--no-revision-audit) disables
               # the audit and every run after it. The legacy `revision_audit` key
               # and the environment opt-outs are deliberately ignored.
               "revision_audit_chain": str(
                   getattr(args, "revision_audit_chain", "on-with-both-judged")
                   or "on-with-both-judged").lower(),
               # The concern ledger and the response-to-reviewers letter are
               # LLM-written deliverables: each gets an independent audit and a
               # one-pass repair. Both are OFF by default (enabled by
               # --concerns-audit on / --response-audit on); `off` records the
               # skip and the deliverable is then reported as unaudited.
               "concern_audit": write_audit_policy(None, args, "concern_audit"),
               "response_audit": write_audit_policy(None, args, "response_audit"),
               # Every auditable writer stage has its own recorded on/off policy
               # and CLI option. Each defaults to OFF except the champion audit,
               # the revision audit and review-finding filtering; an explicit off
               # is a named gap and the affected output is reported unaudited.
               "config_audit": write_audit_policy(None, args, "config_audit"),
               "add_venue_audit": write_audit_policy(None, args, "add_venue_audit"),
               "template_audit": write_audit_policy(None, args, "template_audit"),
               "response_draft_audit": write_audit_policy(None, args, "response_draft_audit"),
               "feedback_audit": write_audit_policy(None, args, "feedback_audit"),
               "rewrite_audit": write_audit_policy(None, args, "rewrite_audit"),
               "integrate_audit": write_audit_policy(None, args, "integrate_audit"),
               # The COLD-START REVIEW's recorded policy: "on" (default) plans one
               # extra independent session per full-scope round; "off" is the
               # documented off switch (`set-cold-start-review` flips it on an
               # existing root). A root with no key plans no probe run.
               "cold_start_review": str(getattr(args, "cold_start_review", COLD_START_REVIEW_DEFAULT)
                                   or COLD_START_REVIEW_DEFAULT),
               # The analysis-code area is revision content, never part of the
               # submission (the path-prefix policy).
               # Where a missing mandatory item goes (default: readme -- no
               # document carries the literal "[AUTHOR_TO_COMPLETE: ...]" marker;
               # the item is recorded in README-AUTHOR-TO-COMPLETE.md beside the
               # cover letter and main text, and the README is never submitted).
               # `document` (`--author-to-complete document`) keeps the
               # in-document marker; `off` (`--author-to-complete off`) moves
               # the item to the package's own MANUAL_STEPS.md. Outside
               # `document`, a shipped marker is a defect.
               "author_to_complete": _atc_mode(getattr(
                   args, "author_to_complete", DEFAULT_AUTHOR_TO_COMPLETE)),
               # Files the operator declares as PLACEHOLDERS (they stand in for
               # data they do not contain). They are ignored as evidence; see
               # `declared_placeholder_paths`.
               "placeholder_files": [str(x) for x in (getattr(
                   args, "placeholder_files", None) or []) if str(x).strip()],
               "placeholder_lookup": str(getattr(args, "placeholder_lookup",
                                                 DEFAULT_PLACEHOLDER_LOOKUP)
                                         or DEFAULT_PLACEHOLDER_LOOKUP),
               # `artifact_policy` is the three-valued policy ("on" and "fix"
               # both fail an unfilled table; `fix` first offers it one repair).
               "artifact_policy": artifact_policy,
               "format_policy": format_policy, "format_fix": format_fix,
               "rewrites": rewrites, "small_rewrites": small_rewrites,
               "large_rewrites": large_rewrites, "revises": revises,
               "integrators": integrators,
               "review_scope": review_scope,
               "created": utcnow(), "version": VERSION}
    _ph_raw = getattr(args, "tolerate_author_tokens", None)
    if _ph_raw is not None:
        _ph = _validate_author_tokens(_ph_raw)
        if _ph:
            ctx.cfg["author_tokens"] = _ph
            print(f"[setup] author tokens:           tolerating {', '.join(_ph)} -- an "
                  f"author-only item carrying one of them is ACCEPTED (the decision records it "
                  f"as a named gap)")
        else:
            print("[setup] author tokens:           off (empty/unset: author-only items are "
                  "author work and the stage refuses)")
    if _pending_profile is not None:
        # The placeholder rules (generic) are recorded so no command dies on a
        # missing profile, but the DECISION is the pending record: `run` checks
        # it before the first stage and replaces both the profile and this key.
        ctx.cfg[PROFILE_BUILD_PENDING_KEY] = dict(
            _pending_profile, created=utcnow(), postponed_by="--no-build-profile")
        print("[setup] venue profile:          build POSTPONED (--no-build-profile): "
              "`run`/`run-decide` author it before the first stage")
    # THE OPT-IN POLICIES. Both defaults (`high`, `on`) are the pipeline exactly
    # as it has always been, so a default root writes NO new key and its
    # `pipeline_config.json` is byte-identical to the pre-profile pipeline's:
    # `--execution-profile high` cannot perturb a root it did not need to
    # describe. A root without either key reads as `high` / `on`, and a root
    # that opted in carries the policy that produced its artifacts (rule 10).
    _profile = str(getattr(args, "execution_profile", EXECUTION_PROFILE_DEFAULT)
                   or EXECUTION_PROFILE_DEFAULT).lower()
    if _profile != EXECUTION_PROFILE_DEFAULT:
        ctx.cfg["execution_profile"] = _profile
    _guided = str(getattr(args, "guided_review", GUIDED_REVIEW_DEFAULT)
                    or GUIDED_REVIEW_DEFAULT).lower()
    if _guided != GUIDED_REVIEW_DEFAULT:
        ctx.cfg["guided_review"] = _guided
        _cold = str(getattr(args, "cold_start_review", COLD_START_REVIEW_DEFAULT)
                    or COLD_START_REVIEW_DEFAULT).lower()
        # With BOTH sources off no review runs: the guided-gap text would claim
        # the cold-start review is the round's discovery source (F078).
        ctx.cfg["guided_review_gap"] = (
            BOTH_REVIEWS_OFF_GAP
            if _guided == "off" and _cold == "off" else GUIDED_REVIEW_GAP)
    # THE BENCHMARK-ONLY CONTENT-EDIT POLICY. Both defaults are "allowed", the
    # historical behaviour, so a default root writes NO new key and keeps a
    # byte-identical pipeline_config.json. A root that opted into strict mode
    # carries the policy that produced its artifacts; absence reads as allowed.
    if getattr(args, "insertions", True) is False:
        ctx.cfg["insertions"] = "off"
    if getattr(args, "deletions", True) is False:
        ctx.cfg["deletions"] = "off"
    # The soft companion of the strict policy. Only an explicit flag writes a
    # key, so a setup that does not use the mode keeps the historical (and
    # byte-identical) pipeline_config.json.
    _prefer = getattr(args, "prefer_rewrite_over_deletion", None)
    if _prefer is not None:
        ctx.cfg["prefer_rewrite_over_deletion"] = "on" if _prefer else "off"
    # The other two benchmark-only soft policies: only an explicit flag writes a
    # key, so a default root keeps its historical (byte-identical) config.
    _prefer_repair = getattr(args, "prefer_repair_over_manual", None)
    if _prefer_repair is not None:
        ctx.cfg["prefer_repair_over_manual"] = "on" if _prefer_repair else "off"
    _retention = getattr(args, "match_rewrites_by_content_retention", None)
    if _retention is not None:
        ctx.cfg["match_rewrites_by_content_retention"] = "on" if _retention else "off"
    # The middle deletion policy: both kinds stay enabled, only the documented
    # removable units may be deleted. Only an explicit flag writes a key, so a
    # setup that does not use the mode keeps the historical config bytes.
    _removable = getattr(args, "soft_deletions", None)
    if _removable is not None:
        ctx.cfg["soft_deletions"] = "on" if _removable else "off"
    # The failure policy. Off is the historical strict path, so a setup that
    # does not name the pair writes NO key and keeps the byte-identical
    # pipeline_config.json. `run --tolerate-fail/--no-tolerate-fail`
    # overrides this record for one invocation without rewriting the root.
    _tol = getattr(args, "tolerate_fail", None)
    if _tol is not None:
        ctx.cfg["tolerate_fail"] = "on" if _tol else "off"
    if round_indices:
        # Traceability: pipeline round k follows built-in schedule round
        # round_indices[k-1]. The recorded per-round lists below already carry
        # the selected plan; this key names WHERE it came from.
        ctx.cfg["round_indices"] = list(round_indices)
    if revision_mode != JOURNAL_MODE_CONTINUE:
        # Journal revision modes (options 1-4) and `init`. The keys are written
        # ONLY for a non-default mode: a default root keeps the exact config it
        # always had (`journal_mode_of` reads a missing key as "continue"), so the
        # historical workflow is byte-compatible down to pipeline_config.json.
        # The feedback keys belong to the modes that actually read a letter.
        ctx.cfg["revision_mode"] = revision_mode
    if scoped_mode_restore is not None:
        # Recorded, not inferred: leaving the scoped mode must restore what the
        # operator passed here, not the built-in defaults.
        ctx.cfg["scoped_mode_restore"] = scoped_mode_restore
    if JOURNAL_MODES[revision_mode]["feedback"]:
        ctx.cfg.update({"journal_feedback": journal_feedback,
                        "journal_feedback_from": journal_feedback_from})
    original = ctx.pristine
    format_fix_report = None
    if format_fix != "off":
        # The formatter works on the POST-migration copy; compare against that
        # too, not against the pre-migration operator-source snapshot (F11).
        _format_baseline = hash_manifest(ctx.pristine)
        # The formatter owns a working corpus. The pristine source remains
        # the evidence used for source integrity and reviewer comparisons.
        working = root / "working_original"
        copy_into(ctx.pristine, working,
                  exclude_top=(README_AUTHOR_INSTRUCTION_NAME,
                               *PAPER_REFINE_GUIDELINE_LEGACY_NAMES), root=root)
        setup_warns = []
        format_fix_report = normalize_formatting_in_dir(
            working, pre_judge_format_policy(ctx), "original", warns=setup_warns,
            artifacts_dir=ctx.reports_dir, template=venue_word_templates(ctx) or None,
            containers=venue_containers(ctx))
        for w in setup_warns:
            print(f"[setup] {w}")
        if not manifests_equal(_format_baseline, hash_manifest(working)):
            original = working
        else:
            rmtree_force(working)
    # The manual-override file lives at the SOURCE PACKAGE ROOT (the parent of
    # raw-data/), and setup materializes that tree as non-revised/. When the
    # operator did not supply one, create the default template there so the
    # directives are discoverable. The file is READ-ONLY afterwards: run/decide
    # verify it and never rewrite or adopt an edited copy. It is created AFTER `source_manifest_raw`, so
    # the operator-source comparison still describes the operator's own bytes;
    # `source_manifest` (below) includes it, so pristine integrity covers it.
    # `run`/`decide` call the same helper for roots that predate this block.
    _gl_backfill = ensure_paper_refine_guideline(ctx, create=True)
    if _gl_backfill.get("action") == "created" and not _gl_backfill.get("problem"):
        print(f"[setup] manual overrides:        created the default template at "
              f"{Path(_gl_backfill['path']).relative_to(root).as_posix()}")
    elif _gl_backfill.get("problem"):
        print(f"[setup] WARNING: {_gl_backfill['problem']}")
    # THE DIRECTORY README (2026-12-13): the operator-mandated description of
    # every special file/directory is generated into the pristine root, so the
    # package carries it from setup onward. It is bookkeeping -- outside every
    # corpus identity and never submitted -- but `ensure_pristine_input` copies
    # the non-evidence part of non-revised/ into every sandbox, so every later
    # run sees it. Written AFTER `source_manifest_raw` (like the guideline) and
    # BEFORE `source_manifest`, so pristine integrity covers it.
    try:
        _dreadme = write_directory_structure_readme(
            ctx.pristine,
            "This folder is the setup-time pristine copy of the source package; "
            "every stage reads it READ-ONLY.")
        print(f"[setup] directory README:        generated "
              f"{_dreadme.relative_to(root).as_posix()}")
    except OSError as exc:
        die(f"could not write the required {DIRECTORY_README_NAME} into "
            f"{PRISTINE_DIR}/: {exc}", code=2)
    # The original's VERSION digest uses the same corpus rule as every other
    # version digest (`manifest_for_sources`: the tracking auxiliaries and the
    # bookkeeping-named files are not corpus content). Recording the whole-tree
    # digest here instead made materialize_a1 die with "A1_1 base/ does not match
    # its source" for any package carrying a stage by-product -- a published
    # `REPLACEMENT_LEDGER-<token>.md` in a continue root's source, a CHANGELOG.md.
    # `source_manifest` above stays the byte-level guard of the pristine copy.
    ctx.state = {"version": STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [], "log": [],
                 "source_manifest": hash_manifest(ctx.pristine),
                 "source_manifest_raw": source_manifest_raw,
                 "source_state_excluded": list(source_state_excluded),
                 "original_digest":
                     manifest_digest(manifest_for_sources([(original, "", CORPUS_EXCLUDE_TOP)])),
                 "original_content_fingerprint":
                     corpus_content_set_fingerprint([(original, "", CORPUS_EXCLUDE_TOP)]),
                 "original_rule_version": BOOKKEEPING_RULE_VERSION,
                 "original_format_fix": format_fix_report,
                 **({"working_original": original.name} if original != ctx.pristine else {}),
                 "judge_salt": os.urandom(8).hex(),
                 # WHICH PIPELINE created this root (see pipeline_identity_note):
                 # every later invocation compares its own digest with this one.
                 # `snapshot_of`/`snapshot_origin` are set when the operator asked
                 # for another root's frozen copy to be used on purpose.
                 "pipeline": _pipeline_state,
                 # The shared runtime that ran setup and everything after it.
                 "agent_common": _runtime_identity,
                 "source": str(source)}
    # ORIGIN PROVENANCE (2026-12-13): both delivered 2026-12-12 roots were
    # seeded from a PREVIOUS pipeline output, so "pristine" protects derived
    # bytes and the author's own original is several hops back. The digest
    # below is additive -- pristine semantics are unchanged -- and names the
    # hop so a reader can tell an operator source from a pipeline output.
    ctx.state["origin"] = {
        "source": str(source),
        "digest": ctx.state.get("original_digest"),
        "captured_at": utcnow(),
        # Classify by the marker the pipeline writes, not by the directory name: an
        # operator directory that happens to start with "corpus" is not a pipeline output.
        "kind": ("pipeline-output"
                 if str((_embedded or {}).get("tool") or "") == "paper-refine"
                 else "operator-source"),
    }
    _prev_origin = None
    try:
        _prev_state = Path(str(source)) / "state.json"
        if _prev_state.is_file():
            _prev_origin = json.loads(read_text_bounded(_prev_state) or "{}").get("origin")
    except (OSError, ValueError):
        _prev_origin = None
    if not isinstance(_prev_origin, dict):
        # A published corpus carries `paper-refine.config.json` but no `state.json`; the
        # origin hop travels there, so the promised parent link is populated.
        _carried_origin = (_embedded or {}).get("origin")
        if isinstance(_carried_origin, dict):
            _prev_origin = _carried_origin
    if isinstance(_prev_origin, dict):
        ctx.state["origin"]["parent"] = _prev_origin
    ctx.state["original_captions"] = scan_captions_in_sources(
        [(ctx.pristine, "", CORPUS_EXCLUDE_TOP)], limit=caption_limit)
    ctx.state["original_lengths"] = scan_lengths_in_sources(
        [(ctx.pristine, "", CORPUS_EXCLUDE_TOP)], profile=venue_profile)
    ctx.state["original_placeholders"] = scan_placeholders_in_sources(
        [(ctx.pristine, "", CORPUS_EXCLUDE_TOP)],
        author_tokens=(getattr(ctx, "cfg", None) or {}).get("author_tokens"))
    ctx.state["original_format"] = scan_format_in_sources(
        [(ctx.pristine, "", CORPUS_EXCLUDE_TOP)], policy=pre_judge_format_policy(ctx))
    # The optional manual-override file at the source root is DATA: record that
    # setup saw it (path, digest, parsed directives and any refused line) so every
    # later command reads the SAME instructions the root was created with, and
    # an unreviewed edit of the guideline is visible.
    # The submission policy: every path whose file or directory name starts with
    # `submi` (case-insensitively) is submitted. Recorded in the config so every
    # later command (and a reader of the root) sees the rule the corpus was set
    # up under; the package itself is scanned for the prefix so setup can warn
    # before a run.
    ctx.cfg["submission_policy"] = "filename-prefix"
    ctx.cfg["submission_prefix"] = SUBMISSION_FILE_PREFIX
    _ss = prefix_submission_set(ctx.pristine)
    if _ss.get("files"):
        print(f"[setup] submission policy:       path prefix "
              f"{SUBMISSION_FILE_PREFIX!r} ({len(_ss['files'])} path(s) submitted: "
              f"{', '.join(_ss['files'][:4])}"
              + (f" ... +{len(_ss['files']) - 4}" if len(_ss["files"]) > 4 else "") + ")")
    else:
        if _ss.get("prefix_present"):
            _why = (f"the only path(s) starting with {SUBMISSION_FILE_PREFIX!r} are in a "
                    f"non-submission area or are bookkeeping/auxiliary")
        else:
            _why = (f"NO file or directory name in the source starts with "
                    f"{SUBMISSION_FILE_PREFIX!r}")
        print(f"[setup] WARNING: submission policy: path prefix "
              f"{SUBMISSION_FILE_PREFIX!r}, but {_why}. The submission will be EMPTY "
              f"until the intended documents are renamed (the pipeline never renames a "
              f"source file).")
    _gl = load_paper_refine_guideline(ctx)
    if _gl.get("found"):
        # `found` means "a guideline path exists", not "it was read": a
        # symlinked/oversized/unreadable file returns found=True with
        # path=None and records the refusal in `problems`. Path(None) raised
        # TypeError, which the OSError guard did not catch (F31).
        _gl_path = _gl.get("path")
        _gl_digest = ""
        if _gl_path:
            try:
                # The same budget `load_paper_refine_guideline` enforces: an
                # oversized file is refused there, so hashing it here would
                # read an unbounded operator/agent-written file for nothing (F16).
                if Path(_gl_path).stat().st_size <= PAPER_REFINE_GUIDELINE_MAX_BYTES:
                    _gl_digest = sha256_files([Path(_gl_path)])[0]
            except OSError:
                _gl_digest = ""
        ctx.cfg["paper_refine_guideline"] = {
            "path": _gl_path, "sha256": _gl_digest,
            "directives": _gl.get("directives") or [],
            "author_instructions": _gl.get("author_instructions") or [],
            "problems": _gl.get("problems") or []}
        for _p in _gl.get("problems") or ():
            print(f"[setup] WARNING: {README_AUTHOR_INSTRUCTION_NAME}: {_p}")
        _ai_error = author_instruction_setup_error(_gl)
        if _ai_error:
            die(_ai_error, code=2)
        print(f"[setup] manual overrides:        {len(_gl.get('directives') or [])} "
              f"directive(s) from {_gl_path or '(the guideline was not read)'}")
        if _gl.get("author_instructions"):
            print(f"[setup] author instructions:     {len(_gl.get('author_instructions') or [])} "
                  f"binding content instruction(s)")
    # The config lives in pipeline_config.json (and is mirrored into state.json so
    # the state file is self-describing, as the run-record contract requires).
    ctx.state["config"] = ctx.cfg
    write_json_atomic(ctx.cfg_path, ctx.cfg)
    ctx.log("setup", detail=f"rounds={rounds} judges={judges_list} rewrites={rewrites} "
                            f"small_rewrites={small_rewrites} "
                            f"large_rewrites={large_rewrites} "
                            f"revises={revises} integrators={[hex(x) for x in integrators]} "
                            f"venue={venue_profile.id} journal={journal or '(unset)'} "
                            f"revision_mode={revision_mode} "
                            f"round_indices={round_indices or '(all)'} "
                            f"files={len(files)} "
                            f"caption_limit={caption_limit} "
                            f"zotero={zotero} "
                            f"placeholders={ctx.state['original_placeholders']['count']}")
    ctx.save_state()
    # The root is usable now: record which commits it was frozen from, beside
    # state.json (the copy itself cannot name them -- it has no git).
    _write_component_manifest(root)
    # state.json exists: the root is a usable pipeline now, so a later `setup`
    # must refuse to touch it (the interrupted-setup branch above keys on this).
    try:
        marker.unlink()
        (root / SETUP_OWNER).unlink(missing_ok=True)
    except OSError as e:
        # Swallowing this left a marker on a COMPLETE root with nothing telling
        # the operator; the next setup's recovery branch keys on it (F183).
        print(f"[setup] WARNING: could not remove the setup marker {marker}: {e}. "
              f"The root is complete and usable; remove the marker manually so a later "
              f"setup does not mistake it for an interrupted run.", file=sys.stderr)
    # Round r's field is {original} + {pins from earlier rounds} + the round's
    # fresh arms (a1, M rewrites, N revisions and the integrated candidates the
    # round's integrator mask selects); a1 always deduplicates against the
    # previous pin (or the original), so an upper bound on the field size is
    # 1 + (r-1) + (1+M+N) + <selected integrations>. Judge sessions are the
    # round's own `--judges` count per member.
    #
    # `--champion-select` is part of the RUNTIME plan: `revise` runs NO
    # integration arm (round_integrators() returns 0 for an undecided round) and
    # both no-judge modes run NO judge session. This estimate/print must use the
    # same rule as drive_round, or the operator is told to budget for sessions
    # the run will never start (F20).
    _csel_plan = str(getattr(args, "champion_select", None) or DEFAULT_CHAMPION_SELECT)
    _planned_masks = [0] * rounds if _csel_plan == "revise" else list(integrators[:rounds])
    round_arms = [integrator_arms(rewrites[r - 1], revises[r - 1], _planned_masks[r - 1])
                  for r in range(1, rounds + 1)]
    field_bound = [r + len(round_pool_ids(rewrites[r - 1], revises[r - 1],
                                         small_rewrites[r - 1], large_rewrites[r - 1]))
                   + len(round_arms[r - 1]) for r in range(1, rounds + 1)]
    est_sessions = (sum(judges_list[r - 1] * field_bound[r - 1] for r in range(1, rounds + 1))
                    if _csel_plan == "judge" else 0)
    print()
    print(f"[setup] pipeline root:          {root}")
    print(f"[setup] venue:                  {venue_profile.id} (\"{venue_profile.label}\"; "
          f"{venue_profile.describe_origin()})")
    print(f"[setup] article type:           {venue_profile.article_type} "
          f"(`{venue_profile.article_type_id}`; "
          f"{len(venue_profile.article_types())} type(s) in the profile"
          + ("" if venue_profile.carries_article_numbers()
             else ", which carries no word limits for it: the stages count and name the "
                  "venue's own numbers")
          + ")")
    print(f"[setup] journal:                {journal or '(not set -- run `set-journal <name>`)'}"
          + ("" if journal else "  (the prompts say \"the target journal\")"))
    if revision_mode != JOURNAL_MODE_CONTINUE:
        print(f"[setup] revision mode:          {revision_mode} (option "
              f"{JOURNAL_MODES[revision_mode]['option']}) -- "
              f"{JOURNAL_MODES[revision_mode]['label']}"
              + (f"; feedback from {journal_feedback_from}" if journal_feedback_from else "")
              + (f"; feedback source {LLM_FEEDBACK_DIR}/ (pre-filtered)"
                 if revision_mode == JOURNAL_MODE_LLM else ""))
    _lim = venue_profile.length_limits()
    if _lim["abstract"].get("cap") is None and _lim["main text"].get("cap") is None:
        print(f"[setup] length limits (M19):     none configured by this venue profile -- the "
              f"counts are recorded and compared with the target journal's own guidelines")
    else:
        _a = "no cap" if _lim["abstract"].get("cap") is None else _lim["abstract"]["cap"]
        _m = "no cap" if _lim["main text"].get("cap") is None else _lim["main text"]["cap"]
        print(f"[setup] length limits (M19):     abstract <= {_a}, "
              f"main text <= {_m} "
              f"({venue_profile.length_limits_source})")
    print(f"[setup] rounds:                 {rounds} (FIXED length; the round-{rounds} champion "
          f"is the final answer)")
    if round_indices:
        print(f"[setup] round indices:          pipeline round(s) 1..{rounds} follow built-in "
              f"schedule round(s) {', '.join(str(i) for i in round_indices)} "
              f"({brief_list(rewrites)} rewrites; {brief_list(integrators, lambda v: hex(v))} "
              f"integrator mask(s))")
    if revision_mode in (JOURNAL_MODE_MAJOR, JOURNAL_MODE_MINOR):
        print(f"[setup] judge panel:            none -- a {revision_mode} revision is "
              f"concern-scoped, and the journal (not a quality panel) decides next")
        print(f"[setup] rewrites per round (M): {rewrites}  (forbidden in this mode)")
        print(f"[setup] revises per round (N):  {revises}  (ONE concern-scoped revision pass; "
              f"the reviewers' points are its only findings)")
        print(f"[setup] integrators per round:  {[hex(x) for x in integrators]}  "
              f"(nothing to integrate without rewrite arms)")
        print(f"[setup] pipeline:               concerns -> revision -> "
              f"{'response -> ' if revision_mode in (JOURNAL_MODE_MAJOR, JOURNAL_MODE_MINOR) else ''}"
              f"{JOURNAL_SUBMISSION_DIR}/ (raw-data/ and README*.md/.txt never submitted; "
              f"code/ never submitted)")
        _jm_skip = True
    else:
        _jm_skip = False
    if not _jm_skip:
        if _csel_plan == "judge":
            print(f"[setup] judges per round:       {judges_list}  (independent judge sessions "
                  f"PER VERSION per round)")
        else:
            print(f"[setup] judges per round:       none -- --champion-select {_csel_plan} "
                  f"runs NO judge panel (the decision is PROVISIONAL)")
        print(f"[setup] rewrites per round (M): {rewrites}  (rewritten candidates "
              f"wstruct<k>/wsent<k> per round: structural and sentence levels)")
        print(f"[setup] rewrite levels per round: small={small_rewrites} (sentence), "
              f"large={large_rewrites} (structural)")
        print(f"[setup] revises per round (N):  {revises}  (reviewed-and-then-revised candidates "
              f"a2..a{{1+N}} per round; ONE $paper-review pass per round feeds all of them)")
        print(f"[setup] integrators per round:  {[hex(x) for x in _planned_masks]}  (bit k-1 selects "
              f"the k-th pool member's integration arm; 0x{INTEGRATOR_ALL:X} = every applicable "
              f"agent"
              + ("; --champion-select revise runs no integration arm"
                 if _csel_plan == "revise" else "") + ")")
        _csel = _csel_plan
        print(f"[setup] champion selection:     {_csel}  ("
              + ("the relative-judgment panel ranks the field and code selects the winner"
                 if _csel == "judge" else
                 f"NO judge panel: auto-promote "
                 f"{'the review-audit-revised a2' if _csel == 'revise' else 'the revised candidate integration arm i<M+2>'}; "
                 f"PROVISIONAL, not certified")
              + ")")
    if not _jm_skip:
        for r in range(1, rounds + 1):
            m, n_ = rewrites[r - 1], revises[r - 1]
            pool = round_pool_ids(m, n_, small_rewrites[r - 1], large_rewrites[r - 1])
            arms = set(round_arms[r - 1])
            if _csel_plan == "revise":
                # round_integrators() is 0 for an undecided round in this mode:
                # no i<k> session is planned, so do not print one.
                print(f"[setup]   round {r}: pool = {', '.join(pool)}  ->  "
                      f"NO integration arm (--champion-select revise)")
                continue
            plan = "; ".join(
                f"{integrate_vid(k + 1)} = {src} <- ({', '.join(v for v in pool if v != src)})"
                + ("" if k + 1 in arms else "  [SKIPPED: integrators bit clear]")
                for k, src in enumerate(pool))
            print(f"[setup]   round {r}: pool = {', '.join(pool)}  ->  {plan}")
        if _csel_plan == "judge":
            print(f"[setup] directed scores/version: 2*judges*(|field|-1) per round "
                  f"({2 * judges_list[0] * (field_bound[0] - 1)} in round 1 at its upper-bound "
                  f"field of {field_bound[0]}, {judges_list[0]} judges; 6*(|field|-1) when "
                  f"judges=3)")
            print(f"[setup] expected judge sessions: ~{est_sessions} over {rounds} round(s) "
                  f"(upper bounds {field_bound}; content-identical field members dedup away)")
            _pair_audit_labels = []
            for _pair_key, _pair_label in (("rewrite_audit", "rewrite"),
                                           ("integrate_audit", "integrate"),
                                           ("template_audit", "conform")):
                try:
                    if write_audit_policy(None, args, _pair_key) == "on-with-both-judged":
                        _pair_audit_labels.append(_pair_label)
                except Exception:                                # noqa: BLE001
                    pass
            if _pair_audit_labels:
                print(f"[setup] pre/post pair panels:   {', '.join(_pair_audit_labels)} "
                      f"-- an accepted repair is also compared with its pre-repair snapshot "
                      f"in a separate report-only panel (extra judge sessions; never in the "
                      f"main field)")
        else:
            print(f"[setup] judge sessions:         none -- --champion-select {_csel_plan} "
                  f"promotes a named version without a panel (PROVISIONAL, not certified)")
    if caption_limit:
        _cap_origin = ("the venue's own published legend limit, carried by its profile"
                       if venue_profile.captions.get("published_limit")
                       else "proposed by the PIPELINE, not by the master prompt or the skills")
        print(f"[setup] figure captions:         <= {caption_limit} words SUGGESTED (pipeline "
              f"check id M18; reported by the rewrite, review, revise, integration and judge "
              f"prompts). "
              f"This length is {_cap_origin}, and it is ADVISORY: an over-limit caption is "
              f"reported, never enforced -- it cannot make a version ineligible or fail a "
              f"decision. Use --caption-limit 0 for no caption suggestion at all.")
    else:
        print("[setup] figure captions:         NO caption suggestion (--caption-limit 0"
              + ("" if venue_profile.captions.get("published_limit") else ", the profile default")
              + "): caption length is never flagged, scored or judged. (Caption length was never "
                "enforced in any case -- the suggestion is opt-in and advisory; "
              + (venue_profile.captions.get("source") or "no venue legend rule is carried")
              + ".)")
    cap = ctx.state["original_captions"]
    _cap_mode = (f"{len(cap['over_limit'])} over the proxy cap of {cap['limit']} words"
                 if cap["limit"] else "no proxy cap configured; counts recorded for the author "
                                      "(compare them with the venue's own per-type legend rule)")
    print(f"[setup] legend scan (source):    {cap['count']} legend(s) found, {_cap_mode}"
          + (f", {len(cap['unparsed'])} file(s) not parseable" if cap["unparsed"] else ""))
    print("[setup] abstract/main-text length: "
          + length_note(ctx.state["original_lengths"])
          + (f"; {len(ctx.state['original_lengths']['unparsed'])} file(s) not parseable"
             if ctx.state["original_lengths"]["unparsed"] else ""))
    ph = ctx.state["original_placeholders"]
    print(f"[setup] hand-off placeholders:   {ph['count']} in the pristine original "
          f"(markers the revision stages must use instead of inventing content; counted and "
          f"reported, never scored)")
    _atc = _atc_mode(getattr(args, "author_to_complete", DEFAULT_AUTHOR_TO_COMPLETE))
    _atc_note = {
        "readme": (f"(no document carries the marker: each missing item is recorded in "
                   f"{AUTHOR_TO_COMPLETE_README} beside the cover letter and main text; the "
                   f"README is never submitted, and a shipped marker is a defect)"),
        "document": ("(the stages scaffold a missing mandatory item with the literal "
                     "\"[AUTHOR_TO_COMPLETE: ...]\" token and list it for the author; the "
                     "marker is a legitimate hand-off)"),
        "off": ("(--author-to-complete off: no file may carry the marker -- a missing item "
                "is left out of the document and recorded in the package's MANUAL_STEPS.md, "
                "and a shipped marker is a defect rather than a hand-off)"),
    }[_atc]
    print(f"[setup] hand-off items:          {_atc} {_atc_note}")
    print("[setup] OOXML formatting scan:   " + format_note(ctx.state["original_format"])
          + "  (code-side proxy; the agents' category-4 formatting sweep is authoritative)")
    _zot_note = {
        "off": "no Zotero tooling (`zot` CLI, MCP service or skill); live fields stay on the "
               "skills' manual route",
        "read": "read-only reference resolution (`zot` CLI, then MCP service, then skill); citation "
                "fields are not edited",
        "edit": "citation edits in the revised copy are allowed; the Zotero library stays "
                "read-only",
        "apply": "citation edits AND single-item field updates are allowed -- this WRITES TO "
                 "YOUR REMOTE ZOTERO ACCOUNT (propose-then-verify protocol via the `zot` CLI)",
    }[zotero]
    print(f"[setup] zotero policy:           {zotero}: {_zot_note}"
          + (f" (route 1 `zot` CLI: {'on PATH' if zot_cli_available() else 'NOT on PATH'})"
             if zotero != "off" else ""))
    print(f"[setup] corpus rule:             the difference-tracking auxiliaries "
          f"(\"*.tracking-<token>.<ext>\" and their \"*.logging-<token>.<ext>\" fallbacks, "
          f"<token> = original / a1 / wstruct<k> / wsent<k> / a<k> / winner<r>) are excluded from every "
          f"judged/pinned corpus (the pipeline writes its own copies under {REDLINE_DIRNAME}/, "
          f"{TRACKING_DIRNAME}/ and {PDF_DIRNAME}/)")
    _art_note = {
        "on": "an unfilled/boilerplate decision artifact FAILS the attempt",
        "fix": "an unfilled/boilerplate decision artifact first gets ONE scoped repair session "
               "(it may only fill cells of the seeded tables, from the rows' own evidence, and "
               "it may only CHANGE files that stage wrote -- a deliverable the stage never wrote "
               "is not repairable, and the stage is re-run instead); the same postcheck then "
               "judges it, and a repair that does not clear it fails the attempt like any other",
        "off": "the detector still runs and is recorded, but never fails an attempt",
    }[artifact_policy]
    print(f"[setup] artifact policy:         {artifact_policy}: {_art_note}")
    _tol_recorded = "on" if tolerate_fail_of(ctx) else "off"
    if tolerate_fail_of(ctx):
        _tol_note = ("a stage that exhausts its retry budget is printed as TOLERATED_FAIL and "
                     "its BEST FAILED TRIAL (most required output files, then fewest FAIL "
                     "messages) is used, so the pipeline continues on the most complete "
                     "attempt; the result stays PROVISIONAL, never certified")
    else:
        _tol_note = ("a stage that exhausts its retry budget FAILS and leaves the round "
                     "incomplete (`run` exits 3); pass --tolerate-fail to use its best failed "
                     "trial instead")
    print(f"[setup] tolerate-fail policy:   {_tol_recorded}: {_tol_note}")
    print(f"[setup] per-round winners:       {root}/round<r>_winner/  (digest-verified against "
          f"the content-addressed pins)")
    # WHICH CODE THIS ROOT WILL RUN (2026-10-16): `setup` froze the script that
    # is running NOW, so a root created from another root's copy runs that
    # copy's code for every later command -- silently, until this note. The
    # 2026-10-15b neohet root was set up that way and its package never saw the
    # checks committed two hours earlier.
    try:
        _ctx = Ctx(root)
        _ctx.load()
        _note = pipeline_snapshot_note(_ctx)
        if _note:
            print(f"[setup] {_note}")
    except Exception as e:                                            # noqa: BLE001
        print(f"[setup] note: the pipeline-snapshot check could not run "
              f"({type(e).__name__}: {e})")
    # THE RECORDED POLICIES. Both defaults are the pipeline unchanged, so
    # printing either line only when it was actually chosen keeps a default
    # root's setup output identical to the pre-profile pipeline's.
    if str(ctx.cfg.get("execution_profile") or "high") != "high":
        print(f"[setup] execution profile: {ctx.cfg.get('execution_profile')} "
              f"(the elaborative rule sections are paged to "
              f"{PROFILE_RULES_REL} in each session sandbox; postchecks unchanged)")
    if str(ctx.cfg.get("guided_review") or "on") != "on":
        if str(ctx.cfg.get("cold_start_review") or "off") == "off":
            print("[setup] guided review: OFF and cold-start review: OFF -- NO review source "
                  "runs in this root; the review-owned classes (M1-M36/J1-J5, D0-D5) are "
                  "recorded as a NAMED GAP and only rewrite/integration candidates compete")
        else:
            print("[setup] guided review: OFF -- the cold-start review runs alone; the guided "
                  "classes (M1-M36/J1-J5, D0-D5) are recorded as a NAMED GAP in every downstream "
                  "sandbox and in pipeline_config.json")
    _edit_note = content_edit_policy_note(ctx)
    if _edit_note:
        if prefer_rewrite_over_deletion(ctx):
            print(f"[setup] content edits: {_edit_note}; the revise/rewrite/integrate prompts "
                  f"state the policy and the postcheck enforces any disabled direction")
        else:
            print(f"[setup] content edits: {_edit_note}; the revise/rewrite/integrate prompts "
                  f"forbid the disabled change and the postcheck rejects a package that "
                  f"inserts/deletes a content unit")
    if str(getattr(args, "revision_audit_chain",
                   "on-with-both-judged") or "on-with-both-judged").lower() == "off":
        print("[setup] WARNING: --no-revision-audit: the post-revise chain (audit -> bounded "
              "repair -> verification) is DISABLED. Every revision arm is accepted unaudited "
              "and only the revised candidate competes; the round is recorded as a NAMED GAP "
              "and is never reported clean.")
    for _audit_key, _audit_flag, _audit_what in (
            ("config_audit", "--config-fill-audit", "config-fill writer"),
            ("add_venue_audit", "--add-venue-audit", "add-venue writer"),
            ("template_audit", "--conform-audit", "template-first writer"),
            ("response_draft_audit", "--response-draft-audit", "response-draft writer"),
            ("feedback_audit", "--feedback-audit", "feedback concern-ledger writer"),
            ("rewrite_audit", "--rewrite-audit", "rewrite candidates"),
            ("integrate_audit", "--integrate-audit", "integrated candidates")):
        if write_audit_policy(None, args, _audit_key) == "off":
            print(f"[setup] WARNING: {_audit_flag} off: the {_audit_what} audit/repair is "
                  f"DISABLED; its output is accepted unaudited; the decision records a "
                  f"named gap")
    print(f"[setup] next: python {shlex.quote(str(root / script.name))} run --root "
          f"{shlex.quote(str(root))}")
    # The resolution trace is written HERE: `reports/` does not exist while the
    # venue is being resolved (the root is created only after it), so the lines
    # are buffered and flushed once the root is there.
    try:
        _rep = Path(root) / "reports"
        _rep.mkdir(parents=True, exist_ok=True)
        _trace_path = _rep / "resolution.log"
        write_text_atomic(_trace_path, "\n".join(_trace) + "\n")
        # The console mirror (`reports/<cmd>-<stamp>.log`) opens only once the
        # root exists, so the early resolve lines are NOT in it; append them so
        # one log carries the whole invocation.
        for _log in sorted(_rep.glob("setup-*.log"))[-1:]:
            try:
                _existing = _log.read_text(encoding="utf-8", errors="replace")
                # The console mirror usually opens AFTER this point, so the
                # resolve lines are missing from it. If a future ordering opens
                # it earlier they are already there -- never write them twice.
                _missing = [ln for ln in _trace if ln not in _existing]
                if _missing:
                    append_text_no_follow(_log, "\n".join(_missing) + "\n")
            except OSError:
                pass
        print(f"[setup] resolution trace:        {_trace_path}")
    except OSError as _exc:
        print(f"[setup] WARNING: could not write the resolution trace: {_exc}",
              file=sys.stderr)
    print(f"[setup] manual mode: add --manual (staging is respected; each round's revise "
          f"prompt appears only after its review marker)")


def _timeout_seconds(args, default: int) -> int:
    """The operator's `--timeout`, keeping an explicit 0 as "no timeout".

    The staged commands that accept `--timeout` route it through here (conform,
    add-venue, the template stage, the audits). `conflicts` validates the same
    non-negative invariant at its own entry point (`cmd_conflicts`) because it
    passes the value straight to the conflict-audit helper. Only the `run` path
    used to validate the value, so `conform --timeout -1` handed a truthy
    negative deadline to `communicate()` and every session died as an immediate
    "TIMEOUT after -1s"; a negative value must be refused before it reaches
    `communicate()`.
    """
    value = getattr(args, "timeout", None)
    seconds = int(default if value is None else value)
    if seconds < 0:
        die("--timeout must be a non-negative number of seconds", code=2)
    return seconds


def _venue_command_root(args, cmd: str) -> Path:
    """The root a `set-venue` / `set-journal` invocation may write to.

    Both commands change a root's CONFIG, so the root must already exist (its
    pipeline_config.json is the file they edit). Before `setup` there is
    nothing to configure: `setup --venue/--journal` is the way to choose the
    rule set a new root starts with.
    """
    root = Path(args.root).resolve()
    if not (root / "pipeline_config.json").is_file():
        die(f"{root} is not a pipeline root yet (no pipeline_config.json): "
            f"run `setup --source <dir> --root {shlex.quote(str(root))} --venue <venue>` first, or point "
            f"--root at an existing root. `{cmd}` edits an existing root's configuration.",
            code=2)
    if (root / SETUP_MARKER).is_file() and not (root / "state.json").is_file():
        # A setup interrupted between writing pipeline_config.json and
        # save_state() leaves exactly this shape. Loading the default empty Ctx
        # and saving it would persist a registry with no source/original digest,
        # and both `setup` and `run` then refuse the root (F217).
        die(f"{root} holds an INTERRUPTED setup (see {SETUP_MARKER}, no state.json yet); "
            f"re-run `setup` with the same arguments to complete it before `{cmd}`.",
            code=2)
    return root


def _print_venue_list(root, as_json: bool) -> None:
    profiles = available_venue_profiles(root)
    if as_json:
        # print_raw: machine-readable output must not carry the datetime prefix.
        print_raw(json.dumps({"venues": [{"id": v["id"], "label": v.get("label"),
                                          "origin": v.get("origin"),
                                          "path": v.get("path"),
                                          "default_journal": v.get("default_journal"),
                                          "description": v.get("description"),
                                          "note": v.get("note"),
                                          "error": v.get("error")}
                                         for v in sorted(profiles.values(),
                                                         key=lambda x: x["id"])]},
                             indent=2, sort_keys=False))
        return
    print("Available venues (a venue is a requirement set, not a journal):")
    for v in sorted(profiles.values(), key=lambda x: x["id"]):
        if v.get("error"):
            print(f"  {v['id']:<24} INVALID: {v['error']}")
            continue
        default = f"; default journal {v['default_journal']!r}" if v.get("default_journal") else ""
        print(f"  {v['id']:<24} {v.get('label')} [{v.get('origin')}]{default}")
        if v.get("description"):
            print(f"  {'':<24} {v['description']}")
        if v.get("note"):
            print(f"  {'':<24} note: {v['note']}")
    print()
    print("Select one with `set-venue <id>`; add your own with")
    print(f"  set-venue <id> --profile /path/to/<id>{VENUE_PROFILE_SUFFIX} "
          f"(installed into <root>/{VENUE_PROFILES_DIRNAME}/).")
    print("See README.md -> \"Venues and journals\" for the profile schema.")


def _print_venue_show(ctx, as_json: bool, notes=()) -> None:
    prof = venue_profile_of(ctx, required=False)
    if prof is None:
        # The venue may be healthy while only the recorded ARTICLE TYPE is not:
        # show the base profile and name the type remedy instead of calling the
        # whole venue unresolved.
        base, _load_err = venue_profile_base(ctx)
        if base is not None:
            prof = base
            notes = list(notes) + [
                f"the recorded article type {str(ctx.cfg.get('article_type') or '')!r} is "
                f"invalid for venue {base.id!r}; the values below describe its default type "
                f"{base.article_type!r}. Run `set-article-type <id>`."]
    all_notes = []
    for note in [str(n) for n in notes] + list(getattr(ctx, "venue_notes", []) or []):
        if note and note not in all_notes:
            all_notes.append(note)
    data = {"root": str(ctx.root),
            "notes": all_notes,
            "venue": venue_id_of(ctx),
            "venue_label": prof.label if prof else None,
            "venue_origin": prof.describe_origin() if prof else None,
            "venue_description": prof.description if prof else None,
            "article_type": (prof.article_type if prof else None),
            "article_type_id": (prof.article_type_id if prof else None),
            "article_types": ([{"id": tid, "label": label, "limits_carried": has}
                               for tid, label, has in prof.article_types()]
                              if prof else None),
            "journal": journal_of(ctx),
            "journal_configured": str(ctx.cfg.get("journal") or ""),
            "length_limits": (prof.length_limits() if prof else None),
            "caption_limit": caption_limit_of(ctx),
            "available": sorted(available_venue_profiles(ctx.root))}
    if as_json:
        print_raw(json.dumps(data, indent=2, sort_keys=False))
        return
    for note in data["notes"]:
        # The load-time venue warnings were captured (and reached JSON) but
        # never printed in text mode.
        print(f"note:    {note}")
    print(f"root:    {ctx.root}")
    print(f"venue:   {venue_id_of(ctx)}" + (f" (\"{prof.label}\", {prof.describe_origin()})"
                                            if prof else "  -- UNRESOLVED"))
    if prof is not None:
        print(f"article: {prof.article_type} (`{prof.article_type_id}` of "
              f"{len(prof.article_types())} type(s); `set-article-type --list`)")
    unset_journal = 'not set -- the prompts say "the target journal"'
    print(f"journal: {journal_of(ctx) or '(' + unset_journal + ')'}")
    if prof is not None:
        limits = prof.length_limits()
        print("limits:  abstract "
              f"{limits['abstract'].get('cap') if limits['abstract'].get('cap') is not None else 'none'}, "
              f"main text "
              f"{limits['main text'].get('cap') if limits['main text'].get('cap') is not None else 'none'}, "
              f"caption suggestion {caption_limit_of(ctx)}")
        print(f"         provenance: {prof.length_limits_source}")
        for label, key in (("abstract", "abstract"), ("main text", "main_text")):
            note = prof.length_limit_note(key)
            if note:
                print(f"         {label} note: {note}")
    if ctx.venue_problems:
        print("problems:")
        for p in ctx.venue_problems:
            print(f"  - {p}")


def _has_control_char(text: str) -> bool:
    """True when `text` carries a C0/C1 control character (CR/LF/TAB included)."""
    return any(ord(ch) < 0x20 or 0x7f <= ord(ch) <= 0x9f for ch in text)


def _validate_journal_name(name: str) -> str:
    """A journal name is free text, but it must be one clean line."""
    text = str(name or "").strip()
    if not text:
        die("the journal name must not be empty (`set-journal \"Journal Name\"`)", code=2)
    if _has_control_char(text) or len(text) > 160:
        die(f"the journal name must be one line of at most 160 characters (got {text!r})", code=2)
    return text


def _validate_feedback_from(name: str) -> str:
    """`--journal-feedback-from` is free text, but it must be one clean line.

    p07 interpolates it verbatim into the response-letter prompt; the sibling
    --journal field has exactly this one-line/length guard for that reason.
    """
    text = str(name or "").strip()
    if _has_control_char(text) or len(text) > 160:
        die(f"--journal-feedback-from must be one line of at most 160 characters "
            f"(got {text!r})", code=2)
    return text


def cmd_set_venue(args) -> None:
    """Select the venue profile a root enforces, and optionally its journal."""
    root = Path(args.root).resolve()
    if getattr(args, "list", False):
        _print_venue_list(root, bool(getattr(args, "json", False)))
        return
    venue_arg = str(getattr(args, "venue", None) or "").strip()
    profile_file = str(getattr(args, "profile", None) or "").strip()
    article_arg = str(getattr(args, "article_type", None) or "").strip().lower()
    show = bool(getattr(args, "show", False))
    journal_arg = getattr(args, "journal", None)
    # `--show` is a display request only when the invocation carries NOTHING to
    # set: with a mutating operand it must behave like its siblings
    # (`set-journal --show NAME`, `set-article-type --show ID`), which apply the
    # value. Returning from the show branch first silently discarded
    # --journal/--article-type/--profile and exited 0 (F239).
    if show and not venue_arg and journal_arg is None and not article_arg and not profile_file:
        # A --show must list a broken root, never refuse it (F043).
        ctx = Ctx(_venue_command_root(args, "set-venue"), strict_venue=False)
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            ctx.load()
        notes = [ln for ln in captured.getvalue().splitlines() if ln.strip()]
        _print_venue_show(ctx, bool(getattr(args, "json", False)), notes)
        return
    # Load a MUTATOR non-strictly: `set-venue --strict-venue` is exactly the
    # repair the strict refusal names, and a strict load died before it could
    # write. The strict verdict is re-applied after the write below (F043).
    _strict = bool(getattr(args, "strict_venue", False))
    ctx = Ctx(_venue_command_root(args, "set-venue"), strict_venue=False)
    ctx.load()
    profile_payload = None
    profile_source = None
    if not venue_arg and profile_file:
        # The documented `set-venue --profile FILE` installs-and-selects the
        # profile described by the file's own `id`, exactly like
        # `setup --venue-profile`. The old code demanded a separate venue id and
        # rejected the documented invocation (F084).
        _pf = Path(profile_file).expanduser()
        if _pf.is_symlink():
            die(f"--profile {profile_file!r} is a symlink; refusing to read bytes that "
                f"can change between validation and installation", code=2)
        if not _pf.is_file():
            die(f"--profile {profile_file!r} is not a readable file", code=2)
        _pdata = read_json(_pf, revive=False)
        if not isinstance(_pdata, (dict, list)):
            die(f"--profile {profile_file!r} is not readable JSON within the byte budget "
                f"(a BOM is accepted; an oversized/unreadable file is not)", code=2)
        profile_payload, profile_source = _pdata, _pf
        try:
            _prof = VenueProfile(_pdata, origin="profile file", path=_pf)
        except VenueProfileError as e:
            die(f"--profile {profile_file!r} is not a valid venue profile: {e}", code=2)
        venue_arg = _prof.id
    if not venue_arg:
        if getattr(args, "journal", None) is not None:
            # `set-venue --journal NAME` (no venue id) is the documented
            # `set-journal NAME` one-liner. It cannot honour the venue-scoped
            # options, so refuse them rather than silently dropping them; the
            # delegated command opens its own run log (no second log here).
            if article_arg or profile_file:
                die("`set-venue --journal NAME` (without a venue id) changes only the "
                    "journal; pass the venue id to apply --article-type/--profile.",
                    code=2)
            return cmd_set_journal(args)
        die("set-venue needs a venue id, e.g. `set-venue generic` "
            "(see `set-venue --list`), or `set-venue --show` to print the current one.\n"
            "       To install a profile of your own: `set-venue <id> --profile FILE`.",
            code=2)
    begin_run_log("set-venue", ctx.root, sys.argv)
    if not VENUE_ID_RE.match(venue_arg.lower()):
        die(f"invalid venue id {venue_arg!r}: letters, digits, '.', '_', '+', '-' only", code=2)
    venue_arg = venue_arg.lower()
    old_profile = venue_profile_of(ctx, required=False)
    old_default_journal = old_profile.default_journal if old_profile is not None else ""
    old_default_article = (old_profile.data["default_article_type"]
                           if old_profile is not None else "")
    installed = None
    if profile_file:
        src = Path(profile_file).expanduser()
        if profile_source is not None and src == profile_source:
            # Reuse the bytes validated above: re-reading the path could install
            # a different profile (a symlink or a concurrent writer) (F53).
            data = profile_payload
        else:
            if src.is_symlink():
                die(f"--profile {profile_file!r} is a symlink; refusing to read bytes "
                    f"that can change between validation and installation", code=2)
            if not src.is_file():
                die(f"--profile {profile_file!r} is not a readable file", code=2)
            data = read_json(src, revive=False)
            if data is None:
                die(f"--profile {profile_file!r} is not readable JSON within the byte "
                    f"budget (missing, a symlink/FIFO/device, oversized, or malformed)",
                    code=2)
        declared = str((data or {}).get("id") or "").strip().lower() \
            if isinstance(data, dict) else ""
        if declared and declared != venue_arg:
            die(f"--profile {profile_file!r} declares id {declared!r} but the command selects "
                f"{venue_arg!r}; make them agree (the file name in "
                f"{VENUE_PROFILES_DIRNAME}/ is what `--venue` resolves, so the id must match).",
                code=2)
        if isinstance(data, dict) and not declared:
            data = dict(data, id=venue_arg)
        try:
            installed = VenueProfile(data, origin=f"installed from {src}")
        except VenueProfileError as e:
            die(f"--profile {profile_file!r} is not a valid venue profile: {e}", code=2)
        venue_arg = installed.id
    try:
        profile = installed or load_venue_profile(venue_arg, root=ctx.root)
    except VenueProfileError as e:
        die(unknown_venue_message(venue_arg, ctx.root) if e.unknown else str(e), code=2)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        done = len([r for r in ctx.state["runs"].values()
                    if r.get("status") in ("done", "running")])
        die(f"this root already has {len(ctx.state['runs'])} run record(s) ({done} done/running): "
            f"the rounds were planned and judged under venue {venue_id_of(ctx)!r}.\n"
            f"       Re-run `set-venue {profile.id} --force` if the change is intended (the "
            f"decision report records the venue of every round, and a new venue makes the "
            f"recorded judgments a mix of two rule sets).")
    # ---- the article type ------------------------------------------------
    # An article type the operator chose is kept when the new venue has it; a
    # type that only came from the old profile's default moves with the venue,
    # and a type the new profile does not know falls back to its default with a
    # note rather than silently borrowing another type's limits.
    article_arg = str(getattr(args, "article_type", None) or "").strip().lower()
    recorded_article = str(ctx.cfg.get("article_type") or "").strip().lower()
    recorded_source = str(ctx.cfg.get("article_type_source") or "").strip().lower()
    if article_arg:
        if article_arg not in profile.article_type_ids():
            die(f"unknown article type {article_arg!r} for venue {profile.id!r} "
                f"(available: {', '.join(profile.article_type_ids())})", code=2)
        article_type_id, article_type_source = article_arg, "operator"
    else:
        kept = recorded_article and (recorded_source == "operator"
                                     or (not recorded_source
                                         and recorded_article != old_default_article))
        if kept and recorded_article in profile.article_type_ids():
            article_type_id, article_type_source = recorded_article, "operator"
        else:
            article_type_id = profile.data["default_article_type"]
            article_type_source = "profile-default"
            if kept:
                print(f"[set-venue] note: venue {profile.id!r} carries no "
                      f"{recorded_article!r} article type; falling back to its default "
                      f"{profile.article_type!r} (`{article_type_id}`). "
                      f"Pick another one with `set-article-type <id>`.")
    profile = profile.with_article_type(article_type_id)

    if journal_arg is not None:
        journal = _validate_journal_name(journal_arg)
        journal_source = "operator"
    else:
        current = str(ctx.cfg.get("journal") or "").strip()
        current_source = str(ctx.cfg.get("journal_source") or "").strip().lower()
        # A journal the OPERATOR typed is kept; a journal that only came from
        # the old profile's default moves with the venue. A root that predates
        # `journal_source` is inferred from the value itself (a journal equal to
        # the old profile's default is treated as inherited).
        kept = current and (current_source == "operator"
                            or (not current_source and current != old_default_journal))
        if kept:
            journal, journal_source = current, "operator"
        elif profile.default_journal:
            journal, journal_source = profile.default_journal, "profile-default"
        else:
            journal, journal_source = "", "unset"
    caption_source = str(ctx.cfg.get("caption_limit_source") or "").strip().lower()
    try:
        caption_limit = int(ctx.cfg.get("caption_limit")
                            if caption_source == "operator"
                            and ctx.cfg.get("caption_limit") is not None
                            else profile.caption_default)
    except (TypeError, ValueError, OverflowError):
        # 1e400 revives as inf; int(inf) raised OverflowError before this named
        # refusal, so the command that must repair the config aborted (F07).
        die(f"the recorded caption_limit {ctx.cfg.get('caption_limit')!r} is not numeric; "
            f"fix the config value (or clear it) before changing the venue.", code=2)
    if journal and getattr(args, "strict_venue", False) \
            and not profile.journal_matches(journal):
        # `setup --strict-venue` and `set-journal --strict-venue` both refuse
        # this mismatch BEFORE the write; this route only warned, so a
        # --strict-venue root could end up with a journal its rule set does not
        # describe.
        die("--strict-venue: " + (
            f"{journal!r} is not one of the journals venue profile {profile.id!r} "
            f"describes ({', '.join(profile.known_journals())}); the venue's rules still "
            f"apply. Use `set-venue <id>` for another rule set."), code=2)
    with ctx.lock("set-venue"):
        _profile_dest = None
        _profile_prior = None
        _profile_existed = False
        if installed is not None:
            dest_dir = ctx.root / VENUE_PROFILES_DIRNAME
            dest_dir.mkdir(parents=True, exist_ok=True)
            _profile_dest = dest_dir / f"{profile.id}{VENUE_PROFILE_SUFFIX}"
            _profile_existed = _profile_dest.exists()
            if _profile_existed:
                try:
                    _profile_prior = read_regular_file(
                        _profile_dest, max_bytes=MAX_JSON_BYTES)
                except OSError as e:
                    # Without the prior bytes the rollback below cannot restore
                    # the file it overwrites, so refuse before installing. The
                    # bounded no-follow reader also refuses a symlinked/oversized
                    # existing profile instead of copying outside bytes (F22).
                    die(f"cannot read the existing profile {_profile_dest}: {e}; "
                        f"refusing to overwrite bytes that cannot be restored")
            write_json_atomic(_profile_dest, profile.to_dict())
            print(f"[set-venue] installed profile -> {_profile_dest}")
            profile = VenueProfile(profile.to_dict(),
                                   origin=f"root-local profile: {_profile_dest}",
                                   path=_profile_dest)
            # The installed file is part of the root's FROZEN bundle: record the
            # new digest, or every later `status` reports a healthy root as
            # tampered with after setup.
            _pipeline = ctx.state.get("pipeline")
            if isinstance(_pipeline, dict):
                _modules = dict(_pipeline.get("modules") or {})
                _modules[VENUE_PROFILES_DIRNAME] = asset_dir_digest(
                    ctx.root, VENUE_PROFILES_DIRNAME)
                _pipeline["modules"] = _modules
        snapshot = profile.to_dict()
        snapshot["origin"] = profile.describe_origin()
        snapshot["recorded"] = utcnow()
        ctx.cfg["venue"] = profile.id
        ctx.cfg["journal"] = journal
        ctx.cfg["journal_source"] = journal_source
        ctx.cfg["article_type"] = profile.article_type_id
        ctx.cfg["article_type_source"] = article_type_source
        ctx.cfg["caption_limit"] = caption_limit
        ctx.cfg["caption_limit_source"] = ("operator" if caption_source == "operator"
                                           else "profile-default")
        ctx.cfg["venue_profile"] = snapshot
        try:
            _save_root_config(ctx, "set-venue",
                              detail=f"venue={profile.id} journal={journal or '(unset)'}")
        except BaseException:
            # A failed config/state save must not leave a profile installed but
            # unselected: put back the entry setup recorded (or remove the new
            # one). If the config file already names the new venue, the profile
            # must stay -- removing it would leave the config pointing at a
            # missing profile.
            if _profile_dest is not None:
                try:
                    _on_disk = read_json(ctx.cfg_path) or {}
                except Exception:                                 # noqa: BLE001
                    _on_disk = {}
                if not isinstance(_on_disk, dict):
                    _on_disk = {}
                if str(_on_disk.get("venue") or "") != profile.id:
                    try:
                        if not _profile_existed:
                            _profile_dest.unlink()
                        elif _profile_prior is not None:
                            write_bytes_atomic(_profile_dest, _profile_prior)
                    except OSError:
                        pass
            raise
    print(f"[set-venue] venue:   {profile.id} (\"{profile.label}\", {profile.describe_origin()})")
    print(f"[set-venue] article: {profile.article_type} (`{profile.article_type_id}`, "
          f"{'operator-set' if article_type_source == 'operator' else 'the profile default'})")
    print(f"[set-venue] journal: {journal or '(not set -- run `set-journal <name>`)'}")
    print(f"[set-venue] caption suggestion: {caption_limit} "
          f"({'operator-set' if caption_source == 'operator' else 'the venue profile default'})")
    if _strict:
        _, _remaining = venue_config_findings(ctx)
        if _remaining:
            die("--strict-venue: the venue/journal configuration still has problems after "
                "the change: " + "; ".join(_remaining[:4]), code=2)
    if not journal:
        print("[set-venue] note:    no journal configured; the prompts will say "
              "\"the target journal\".")
    elif not profile.journal_matches(journal):
        print(f"[set-venue] warning: the journal {journal!r} is not one of the journals venue "
              f"{profile.id!r} describes ({', '.join(profile.known_journals())}); the venue's "
              f"rules still apply. Run `set-journal <name>` to change the journal, or "
              f"`set-venue <id>` for another rule set.")
    limits = profile.length_limits()
    if limits["abstract"].get("cap") is None and limits["main text"].get("cap") is None:
        print("[set-venue] limits:  this venue profile sets no abstract/main-text cap; the "
              "stages record the counts and compare them with the target journal's guidelines.")
    else:
        _a = "no cap" if limits["abstract"].get("cap") is None else limits["abstract"]["cap"]
        _m = "no cap" if limits["main text"].get("cap") is None else limits["main text"]["cap"]
        print(f"[set-venue] limits:  abstract <= {_a}, main text <= {_m} "
              f"({profile.length_limits_source})")
    print(f"[set-venue] next:    python {Path(__file__).name} run --root "
          f"{shlex.quote(str(ctx.root))}  "
          f"(existing roots keep their completed rounds; `retry`/`run` re-stage the rest)")


def _article_type_list_lines(profile) -> list:
    """`set-article-type --list` / the refusal message: the type table."""
    lines = [f"Article types of venue {profile.id!r} (\"{profile.label}\"):"]
    for tid, label, has_limits in profile.article_types():
        limits = profile.with_article_type(tid).length_limits()
        if has_limits:
            _a = ("no cap" if limits["abstract"].get("cap") is None
                  else limits["abstract"]["cap"])
            _m = ("no cap" if limits["main text"].get("cap") is None
                  else limits["main text"]["cap"])
            caps = f"abstract <= {_a}, main text <= {_m}"
        else:
            caps = "no numbers carried: the stages count and name the venue's own limit"
        marker = " (default)" if tid == profile.data["default_article_type"] else ""
        lines.append(f"  {tid:<24} {label}{marker}\n"
                     f"  {'':<24} {caps}")
    lines.append("")
    lines.append("Select one with `set-article-type <id>` (or `setup --article-type <id>`); "
                 "the prompts, the M19 caps and the decision report follow it.")
    return lines


def cmd_set_article_type(args) -> None:
    """Select the venue's ARTICLE TYPE (Article, Brief Communication, ...).

    A venue publishes several content types, each with its own limits; the
    profile carries the table and this command records which one the submission
    is. Selecting a type the profile has no numbers for never borrows another
    type's caps: the stages count and name the venue's own limit instead.
    """
    ctx = Ctx(_venue_command_root(args, "set-article-type"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        ctx.load()
    notes = [ln for ln in captured.getvalue().splitlines() if ln.strip()]
    # The ARTICLE TYPE may be the only broken part of the configuration: an
    # unknown recorded type made `venue_profile_of` return None, so this very
    # command died with "fix the venue first" -- the dead end F031 removed from
    # `status`. Load the venue without applying the recorded type, then apply it
    # only when it is one the profile carries.
    profile, load_err = venue_profile_base(ctx)
    if profile is None:
        for note in notes:
            print(note)
        if load_err is not None and load_err.unknown:
            die(unknown_venue_message(venue_id_of(ctx), ctx.root))
        die(f"the venue profile selected by this root cannot be used: {load_err}\n"
            f"       Fix the file (`set-venue --list` shows the profiles), then retry.")
    _recorded_type = str(ctx.cfg.get("article_type") or "").strip().lower()
    if _recorded_type and _recorded_type in profile.article_type_ids():
        profile = profile.with_article_type(_recorded_type)
    wanted = str(getattr(args, "article_type", None) or "").strip().lower()
    if getattr(args, "list", False) or (getattr(args, "show", False) and not wanted):
        if getattr(args, "json", False):
            print_raw(json.dumps({"root": str(ctx.root), "venue": profile.id,
                                  "article_type": profile.article_type,
                                  "article_type_id": profile.article_type_id,
                                  "notes": notes,
                                  "article_types": [
                                      {"id": tid, "label": label,
                                       "limits_carried": has,
                                       "caps": (lambda lim: {"abstract": lim["abstract"]["cap"],
                                                             "main_text": lim["main text"]["cap"]})(
                                           profile.with_article_type(tid).length_limits()),
                                       "default": tid == profile.data["default_article_type"]}
                                      for tid, label, has in profile.article_types()]},
                                 indent=2))
            return
        for note in notes:
            print(note)
        if getattr(args, "list", False):
            for line in _article_type_list_lines(profile):
                print(line)
        else:
            _print_venue_show(ctx, False, notes)
        return
    if not wanted:
        die("set-article-type needs an article-type id, e.g. "
            "`set-article-type brief-communication` (`set-article-type --list` shows the "
            "types this venue's profile carries), or `set-article-type --show`.", code=2)
    if wanted not in profile.article_type_ids():
        die(f"unknown article type {wanted!r} for venue {profile.id!r} "
            f"(available: {', '.join(profile.article_type_ids())}).\n"
            f"       A type the profile does not carry can be added to a copy of the profile "
            f"and installed with `set-venue {profile.id} --profile <file>`.", code=2)
    begin_run_log("set-article-type", ctx.root, sys.argv)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        die(f"this root already has {len(ctx.state['runs'])} run record(s): its prompts, caps "
            f"and judgments belong to the "
            f"{profile.article_type!r} type.\n"
            f"       Re-run `set-article-type {wanted} --force` if the change is intended.")
    with ctx.lock("set-article-type"):
        ctx.cfg["article_type"] = wanted
        ctx.cfg["article_type_source"] = "operator"
        _save_root_config(ctx, "set-article-type", detail=wanted)
    chosen = profile.with_article_type(wanted)
    limits = chosen.length_limits()
    print(f"[set-article-type] article type: {chosen.article_type} (`{wanted}`) for venue "
          f"{profile.id} (\"{profile.label}\")")
    if not chosen.carries_article_numbers():
        print("[set-article-type] note: this profile carries no word limits for that type; the "
              "stages count and name the venue's own limit (see "
              "`venue_profiles/README.md` to add the numbers to a copy of the profile).")
    else:
        _a = "no cap" if limits["abstract"].get("cap") is None else limits["abstract"]["cap"]
        _m = "no cap" if limits["main text"].get("cap") is None else limits["main text"]["cap"]
        print(f"[set-article-type] M19 caps: abstract <= {_a}, main text "
              f"<= {_m} ({chosen.length_limits_source[:120]})")
    other = [tid for tid, _label, _has in profile.article_types() if tid != wanted][:4]
    if other:
        print(f"[set-article-type] others: {', '.join(other)}  (`set-article-type --list`)")


def cmd_set_journal(args) -> None:
    """Set the target journal (free text; selects no rule set by itself)."""
    show = bool(getattr(args, "show", False))
    name = str(getattr(args, "journal", None) or "").strip()
    if show and not name:
        # A --show must list a broken root, never refuse it (F043).
        ctx = Ctx(_venue_command_root(args, "set-journal"), strict_venue=False)
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            ctx.load()
        notes = [ln for ln in captured.getvalue().splitlines() if ln.strip()]
        _print_venue_show(ctx, bool(getattr(args, "json", False)), notes)
        return
    if not name:
        die("set-journal needs a journal name, e.g. `set-journal \"Nature Biotechnology\"` "
            "(or `set-journal --show` to print the current one)", code=2)
    # Load non-strictly so the repair command can run; `--strict-venue` is
    # re-applied after the journal is written (F043).
    _strict = bool(getattr(args, "strict_venue", False))
    ctx = Ctx(_venue_command_root(args, "set-journal"), strict_venue=False)
    ctx.load()
    begin_run_log("set-journal", ctx.root, sys.argv)
    journal = _validate_journal_name(name)
    profile = venue_profile_of(ctx, required=False)
    mismatch = None
    if profile is not None and not profile.journal_matches(journal):
        mismatch = (f"{journal!r} is not one of the journals venue profile {profile.id!r} "
                    f"describes ({', '.join(profile.known_journals())}); the venue's rules "
                    f"still apply. Use `set-venue <id>` for another rule set.")
        if getattr(args, "strict_venue", False):
            # `setup --strict-venue` refuses exactly this mismatch BEFORE it
            # writes anything, with the same usage/refusal code.
            die("--strict-venue: " + mismatch, code=2)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        die(f"this root already has {len(ctx.state['runs'])} run record(s): every prompt names "
            f"the journal it was written for.\n"
            f"       Re-run `set-journal {journal!r} --force` if the change is intended.")
    with ctx.lock("set-journal"):
        ctx.cfg["journal"] = journal
        ctx.cfg["journal_source"] = "operator"
        _save_root_config(ctx, "set-journal", detail=journal)
    print(f"[set-journal] journal: {journal} (venue {venue_id_of(ctx)})")
    if mismatch:
        print(f"[set-journal] warning: {mismatch}")
    if _strict:
        _, _remaining = venue_config_findings(ctx)
        if _remaining:
            die("--strict-venue: the venue/journal configuration still has problems after "
                "the change: " + "; ".join(_remaining[:4]), code=2)


ADD_VENUE_PROMPT = """\
=== TASK: create or update ONE venue profile, and download its recent exemplars ===

You are working inside a SANDBOX. The shared venue store `@@DEST@@` is READ-ONLY here, so
write EVERY artifact into `@@STAGE@@/` in this sandbox, using the store's own layout
(`@@STAGE@@/@@VENUE@@.json`, `@@STAGE@@/README.md`, `@@STAGE@@/@@VENUE@@.official/`,
`@@STAGE@@/@@VENUE@@.manuscripts/`). The ORCHESTRATOR validates and publishes that staging
tree into the shared store after you finish -- never try to write to `@@DEST@@` yourself,
and never treat the read-only store as a failure. Do BOTH jobs below, in order, and finish
with the completion marker.

## 1. The venue profile (JSON)

Write or UPDATE `@@STAGE@@/@@VENUE@@.json`, copying the store's current README (and, when
it exists, the current `@@VENUE@@.json`) into `@@STAGE@@/` first so your edit is an UPDATE
of the real files. It must validate against the schema in `@@DEST@@/README.md` (read it
first). Required shape:

  * `"id"`: exactly `"@@VENUE@@"` (a slug);
  * `"label"`: the venue's human name; `"short"`: a short name for prompts;
  * `"journals"`: the journals this rule set covers (free-text names), plus
    `"accepts_any_journal": true` only when it is genuinely journal-agnostic;
  * `"article_types"`: a NON-EMPTY list of the venue's content types, each with
    `"id"` (slug), `"label"`, and `"length_limits"` carrying `abstract`/`main_text`
    entries of the form `{"base": <words|null>, "relaxation": <factor >= 1.0|null>,
    "note": "<where the number comes from>"}` -- use `null` when the venue publishes no
    number for that type (never invent one; say so in `"note"`);
  * `"captions"`, `"submission"` (cover letter / format guidance), `"prompt"` (the venue
    phrases the prompts use) and `"description"` as the README documents them;
  * every number must cite the venue's own author guidelines in its `"note"` (URL + what
    the page states). If a value cannot be verified, write `null` and say so -- never
    guess a limit.

Update `@@STAGE@@/README.md`: add (or refresh) ONE row for `@@VENUE@@` in the "Shipped
profiles" table with a one-sentence description, whose FIRST COLUMN is exactly
`` `@@VENUE@@` ``. If the store already carries a profile for the same journal under ANOTHER
id, do NOT edit that venue's row -- add a row for your id. Do not restructure the file.

## 2. Official journal templates (AUTHORITATIVE, if the venue publishes them)

Most venues publish their own Word and/or LaTeX template (for example Frontiers:
`https://www.frontiersin.org/Design/zip/Frontiers_Word_Templates.zip` and
`https://www.frontiersin.org/design/zip/Frontiers_LaTeX_Templates.zip`). Find the equivalents
for THIS venue on its own author-guidelines page and:

  * download each template archive into `@@STAGE@@/@@VENUE@@.official/` (keep the `.zip` too),
    then UNZIP it in place (subdirectories are fine) so the `.docx`/`.dotx`/`.tex`/`.cls`/`.sty`
    files are readable;
  * write `@@STAGE@@/@@VENUE@@.official/manifest.json` as a list of
    `{"source_url": ..., "archive": <file>, "files": [<extracted files>], "retrieved":
      "<ISO date>", "license_note": "<what the venue says about reuse>"}` objects;
  * if the venue publishes NO template, do not invent one: say so in the transcript and skip
    this section.

## 3. Recent exemplar manuscripts (structure input ONLY, ADVISORY)

Download recently published ARTICLE-TYPE examples for this venue into
`@@STAGE@@/@@VENUE@@.manuscripts/`, preferring the venue's OWN website / official OA pages
(@@ARTICLE_TYPE@@). Rules:

  * obey robots.txt, terms of service and paywalls: open-access articles only; never
    bypass a login, a paywall or a CAPTCHA;
  * for EACH article, save the source when it is a text format (`.tex`, `.md`, `.txt`) OR
    write a STRUCTURE-ONLY transcription as `<name>.md` -- a Markdown heading line for
    every section of the published article in its published order (`# Title`,
    `## Abstract`, `## Introduction`, ...), plus one line per statement section (data
    availability, ethics, funding, author contributions, competing interests,
    acknowledgements) when the article carries it. DO NOT paste the article's prose into
    the transcription: headings and statement NAMES only;
  * keep the downloaded PDF/HTML when licensing allows it, named `<name>.pdf`/`<name>.html`;
  * write `@@STAGE@@/@@VENUE@@.manuscripts/manifest.json` as a list of
    `{"article": <file>, "transcription": <file|null>, "source_url": ..., "doi": ...,
      "license": ..., "retrieved": "<ISO date>"}` objects -- one per article;
  * aim for 8-15 articles of the target article type from the last ~3 years; if you can
    only reach fewer, save what you have and say so in the transcript.

## 4. Finish

Write `_pipeline_done.json` in this sandbox with
`{"stage": "add-venue", "status": "complete", "error": null}` (or `"failed"` with a short
error). The orchestrator then validates the JSON profile and derives the structure-only
template pack itself -- do NOT write anything under `@@STAGE@@/@@VENUE@@.templates/`.
`"complete"` means the STAGING TREE is complete; a read-only shared store is expected.
"""


def add_venue_prompt(venue_id: str, dest: Path, journal: str = "",
                     article_type: str = "", want_download: bool = True,
                     stage: str = "store", sandbox: Path = None,
                     execution_profile: str = EXECUTION_PROFILE_DEFAULT) -> str:
    """The `add-venue` agent prompt (profile + README + OA exemplar downloads)."""
    text = (ADD_VENUE_PROMPT
            .replace("@@DEST@@", str(dest))
            .replace("@@STAGE@@", stage)
            .replace("@@VENUE@@", venue_id)
            .replace("@@ARTICLE_TYPE@@", article_type or "the venue's main research article"))
    if not want_download:
        # The body sections below are replaced with an explicit SKIP, but the
        # introduction used to keep commanding BOTH jobs. Generate it from the
        # same flag so the prompt never asks for the download it skipped.
        text = text.replace(
            "=== TASK: create or update ONE venue profile, and download its recent exemplars ===",
            "=== TASK: create or update ONE venue profile ===")
        text = text.replace("Do BOTH jobs below, in order, and finish",
                            "Do the PROFILE job below, and finish")
        head, _, _tail = text.partition("## 2. Official journal templates")
        text = (head + "## 2. Official journal templates (SKIPPED: `--no-download`)\n\n"
                "Do NOT download anything for this request: the operator will supply the "
                "official template files in `@@STAGE@@/@@VENUE@@.official/` and the exemplars in "
                "`@@STAGE@@/@@VENUE@@.manuscripts/` themselves. Your job is the profile and the "
                "README row ONLY. Keep section 4's completion contract.\n\n## 4. Finish\n\n"
                "Write `_pipeline_done.json` in this sandbox with\n"
                "`{\"stage\": \"add-venue\", \"status\": \"complete\", \"error\": null}` (or "
                "`\"failed\"` with a short error).\n"
                ).replace("@@DEST@@", str(dest)).replace("@@STAGE@@", stage).replace(
                    "@@VENUE@@", venue_id)
    if journal:
        text += f"\n\nTarget journal (for `journals` and the prompts): {journal}.\n"
    finish = "## 4. Finish"
    self_audit = write_post_self_audit_block("add-venue")
    if finish in text:
        text = text.replace(finish, self_audit + "\n\n" + finish, 1)
    else:
        text = text.rstrip() + "\n\n" + self_audit + "\n"
    _sb = sandbox
    _tmp_home = None
    if _sb is None and execution_profile != EXECUTION_PROFILE_DEFAULT:
        # A temporary sandbox only lets the medium-profile pager render the
        # prompt blocks; it must be removed after rendering (F49).
        _tmp_home = tempfile.TemporaryDirectory(prefix="paper-add-venue-prompt-")
        _sb = Path(_tmp_home.name)
    try:
        try:
            _blocks = pageable_rule_blocks(default_venue_profile(),
                                           DEFAULT_AUTHOR_TO_COMPLETE)
        except Exception:                                         # noqa: BLE001
            _blocks = []
        _inner = ("\n" + write_pre_verification_block("add-venue") + "\n" + text)
        return with_context_budget(page_stage_prompt(
            _sb, _inner, _blocks, "add_venue", execution_profile,
            contradiction_rule=CONTRADICTION_RULE))
    finally:
        if _tmp_home is not None:
            _tmp_home.cleanup()


def _merge_tree(src: Path, dst: Path, notes: list = None) -> int:
    """Copy every file under `src` into `dst` (creating paths); count writes.

    Every symlink -- a source entry the staged agent planted, a symlinked source
    ROOT, or a destination already carrying one -- is refused/replaced instead
    of followed: `rglob` + `is_file()` followed a source link (copying a host
    file into the shared venue store), a symlinked `src` made `rglob` enumerate
    the link's target, and `copy2` followed a destination link (overwriting its
    external target).
    """
    src, dst = Path(src), Path(dst)
    if src.is_symlink():
        # The loop below refuses links INSIDE src, but `Path.rglob` on a
        # symlinked src enumerates the TARGET's files as ordinary regular
        # files, so every one of them was published.
        raise OSError(f"refusing to publish from symlinked directory {src}")
    # A symlinked DESTINATION was never checked: `target.parent.mkdir` and
    # `os.replace` both follow it and write outside the venue store (F005).
    if dst.is_symlink():
        raise OSError(f"refusing to publish through symlinked directory {dst}")
    _refuse_symlinked_parent(dst)
    written = 0
    for p in sorted(src.rglob("*")):
        if p.is_symlink():
            # Do not drop a staged link silently: its disappearance is a named
            # gap, not a successful publication (F031).
            if notes is not None:
                notes.append(f"{p.relative_to(src).as_posix()}: skipped a symlinked "
                             f"staged entry (not published)")
            continue
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        target = dst / rel
        cur = dst
        for part in rel.parts[:-1]:
            cur = cur / part
            if cur.is_symlink():
                raise OSError(f"refusing to publish through symlinked directory {cur}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_symlink():
            target.unlink()
        elif target.is_file():
            try:
                if sha256_file(target) == sha256_file(p):
                    continue
            except OSError:
                pass
        tmp = target.with_name(f".{target.name}.merge-{os.getpid()}-{time.time_ns()}")
        try:
            shutil.copy2(p, tmp)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
        written += 1
    return written


def _readme_has_venue_row(line: str, vid: str) -> bool:
    """True when one README table line is the venue's OWN row.

    The venue's row is the one whose FIRST cell is the backticked id. Matching
    any table line that merely CONTAINS `` `vid` `` accepted a schema row, so a
    missing venue row was never added/replaced (and a schema line could be
    overwritten) -- F94 -- and the post-publish substring check could never
    catch it -- F162.
    """
    if not line.startswith("|"):
        return False
    cells = line.split("|")
    return len(cells) > 1 and cells[1].strip() == f"`{vid}`"


def _merge_readme_row(staged: Path, dest: Path, vid: str,
                      profile: dict = None) -> str:
    """Publish one venue's row from the staged README into the shared one.

    Returns "created" (no README existed), "updated" (the venue's row was
    replaced), "appended"/"synthesized" (the row was added to the table) or
    "unchanged". When the agent's staged README has no row for THIS id (it may
    have refreshed another venue's row for the same journal), the row is
    SYNTHESIZED from the validated profile, so the README always names the id.
    """
    staged_lines = []
    if staged is not None:
        # The staging tree is agent-writable: read the staged README through the
        # bounded, no-follow reader so a huge or special file cannot block/OOM
        # publication (F77).
        text = read_text_bounded(staged)
        if text is not None:
            staged_lines = text.splitlines()
    rows = [ln for ln in staged_lines if _readme_has_venue_row(ln, vid)]
    synthesized = False
    if not rows:
        label = str((profile or {}).get("label") or vid)
        desc = str((profile or {}).get("description") or "").strip() or \
            f"{label} (created by `add-venue`)"
        rows = [f"| `{vid}` | {desc} |"]
        synthesized = True
    row = rows[0]
    if dest.is_dir():
        # A directory at the destination is not a README to merge; the atomic
        # replace below raised IsADirectoryError and aborted `add-venue` (F28).
        return ("refused (the destination README is a directory; it was neither read "
                "nor replaced)")
    if not dest.is_file():
        write_text_atomic(dest, row + "\n")
        return "created"
    if dest.is_symlink():
        # The later atomic write replaces the link, but the READ still followed
        # it: an external file's contents were copied into the published venue
        # README (F187). Refuse instead of reading through a link.
        return ("refused (the destination README is a symlink; it was neither read "
                "nor replaced)")
    text = read_text_bounded(dest)
    if text is None:
        return ("unreadable (not a regular file within the size budget); the profile "
                "was published but its README row was not merged")
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if _readme_has_venue_row(ln, vid):
            if ln == row:
                return "unchanged"
            lines[i] = row
            write_text_atomic(dest, "\n".join(lines) + "\n")
            return "updated"
    # Insert at the END of the "Shipped profiles" table -- the table the README
    # documents as the venue list. The file carries several tables, and a row
    # appended to the schema table (which also has backticked first cells) is
    # worse than no row.
    anchor = None
    heading = next((i for i, ln in enumerate(lines)
                    if ln.strip().lower().startswith("## shipped profiles")), None)
    if heading is not None:
        i = heading
        while i < len(lines) and not lines[i].startswith("|"):
            i += 1
        while i < len(lines) and lines[i].startswith("|"):
            anchor = i
            i += 1
    if anchor is None:
        venue_row_re = re.compile(r"^\|\s*`[a-z0-9._+-]+`\s*\|")
        anchor = max((i for i, ln in enumerate(lines) if venue_row_re.match(ln)), default=None)
    if anchor is None:
        anchor = max((i for i, ln in enumerate(lines) if ln.startswith("|")), default=None)
    if anchor is None:
        lines.append(row)
    else:
        lines.insert(anchor + 1, row)
    write_text_atomic(dest, "\n".join(lines) + "\n")
    return "synthesized" if synthesized else "appended"


def _add_venue_staged_roots(sb: Path, notes: list = None) -> list:
    """The add-venue staging roots, refusing a symlinked `store/` (F007).

    `is_file()`/`is_dir()` FOLLOW an ancestor symlink, so a planted
    `store -> /outside` made the publisher read the profile/README and copy the
    official tree from the host into the shared venue store; only the final
    component was checked. Refuse the staged `store/` itself (and a non-directory
    entry of that name) and keep the sandbox root, which is not reached through
    an agent-planted link.
    """
    sb = Path(sb)
    roots = []
    for cand in (sb / "store", sb):
        if cand != sb:
            if cand.is_symlink():
                if notes is not None:
                    notes.append(f"{cand.name}: refused a symlinked staging directory")
                continue
            if cand.exists() and not cand.is_dir():
                if notes is not None:
                    notes.append(f"{cand.name}: refused a staging entry that is not a directory")
                continue
        roots.append(cand)
    return roots


def publish_add_venue_staging(sb: Path, dest: Path, vid: str) -> dict:
    """Publish a completed `add-venue` sandbox into the shared store.

    The agent works in a sandbox that can only write inside itself, so it stages
    the store's exact layout under `<sandbox>/store/`. This copies the staged
    profile, the venue's README row, and the `.official`/`.manuscripts` corpora
    into `dest`, then the caller validates and derives the template pack.
    """
    out = {"profile": None, "readme": "unchanged", "official_files": 0,
           "manuscript_files": 0, "sandbox": str(sb), "notes": []}
    roots = _add_venue_staged_roots(sb, out["notes"])
    # The profile/README writes below have no parent-link guard of their own;
    # `_merge_tree` refuses one for the corpora. Apply the same containment
    # rule once here so a symlinked store component cannot redirect the
    # profile or README outside the venue store (F206).
    if dest.is_symlink():
        raise OSError(f"refusing to publish through symlinked directory {dest}")
    _refuse_symlinked_parent(dest)
    profile = next((r / f"{vid}{VENUE_PROFILE_SUFFIX}" for r in roots
                    if (r / f"{vid}{VENUE_PROFILE_SUFFIX}").is_file()), None)
    if profile is not None and profile.is_symlink():
        # A staged link would copy its external target into the shared store.
        out["notes"].append("profile: refused a symlinked staged profile")
        profile = None
    if profile is not None:
        target = dest / f"{vid}{VENUE_PROFILE_SUFFIX}"
        if target.is_symlink():
            target.unlink()
        tmp = target.with_name(f".{target.name}.merge-{os.getpid()}-{time.time_ns()}")
        try:
            shutil.copy2(profile, tmp)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise
        out["profile"] = str(target)
    staged_readme = next((r / "README.md" for r in roots if (r / "README.md").is_file()), None)
    staged_profile = None
    if profile is not None:
        # Bounded, no-follow JSON reader: `profile.read_text()` here had no size
        # cap and no symlink/FIFO guard (F77).
        staged_profile = read_json(profile, revive=False)
        if not isinstance(staged_profile, dict):
            staged_profile = None
    out["readme"] = _merge_readme_row(staged_readme, dest / "README.md", vid, staged_profile)
    official = next((r / f"{vid}{VENUE_OFFICIAL_SUFFIX}" for r in roots
                     if (r / f"{vid}{VENUE_OFFICIAL_SUFFIX}").is_dir()), None)
    if official is not None and official.is_symlink():
        # The staged agent controls `store/`; a link here would publish the
        # target's whole tree into the shared venue store (the profile branch
        # above refuses the same shape). Do not raise in the caller: the
        # operator gets a note and the rest of the staging still publishes.
        out["notes"].append(f"{official.name}: refused a symlinked staged directory")
    elif official is not None:
        out["official_files"] = _merge_tree(
            official, dest / f"{vid}{VENUE_OFFICIAL_SUFFIX}", out["notes"])
    manuscripts = next((r / f"{vid}{VENUE_EXEMPLAR_SUFFIX}" for r in roots
                        if (r / f"{vid}{VENUE_EXEMPLAR_SUFFIX}").is_dir()), None)
    if manuscripts is not None and manuscripts.is_symlink():
        out["notes"].append(f"{manuscripts.name}: refused a symlinked staged directory")
    elif manuscripts is not None:
        out["manuscript_files"] = _merge_tree(
            manuscripts, dest / f"{vid}{VENUE_EXEMPLAR_SUFFIX}", out["notes"])
    for rel, why in (("PUBLISH.md", "the agent explained a publish blocker"),
                     ("_pipeline_done.json", "the agent's completion marker")):
        if (sb / rel).is_file():
            out["notes"].append(f"{rel}: {why}")
    return out


def latest_add_venue_sandbox(dest: Path, vid: str):
    """The newest `<dest>/.add-venue/<vid>-*` sandbox, or None."""
    base = Path(dest) / ".add-venue"
    if not base.is_dir() or base.is_symlink():
        return None
    # Match the EXACT `<vid>-<stamp>` segment, not a name prefix: for
    # vid="nature", `nature-biotechnology-2026...` also startswith "nature-"
    # and sorted after the operator's own `nature-...` sandbox, so
    # `--publish-only` opened another venue's staging.
    pat = re.compile(r"^" + re.escape(vid) +
                     r"-(\d{8}T\d{6})(\d{6})?Z(?:-[0-9a-f]+)?(?:_try(\d+))?$")

    def _stamp_key(p: Path):
        # Sort by the PARSED stamp, not by the name: for the same second `...Z`
        # sorts after `...123456Z-...`, so the older whole-second sandbox won.
        m = pat.match(p.name)
        return (m.group(1), m.group(2) or "", p.name.split("_try", 1)[0],
                int(m.group(3) or 1))

    cands = sorted((p for p in base.iterdir()
                    if p.is_dir() and not p.is_symlink() and pat.match(p.name)),
                   key=_stamp_key)
    return cands[-1] if cands else None


def template_stage_record(ctx: Ctx) -> dict:
    """The recorded, PASSED template-first stage for this root ({} when none)."""
    st = (ctx.state or {}).get("template_stage") or {}
    if not isinstance(st, dict) or not st.get("ok") or not st.get("dir"):
        return {}
    # `template_stage.dir` is STATE DATA, not a trusted path fragment: an
    # absolute path or a `..` escape made `ctx.root / dir` discard the root and
    # let round 1 copy an outside tree as the manuscript base (F153). Every
    # other recorded path (`winner_dir`, ...) is already containment-checked;
    # do the same here and treat a damaged value as "no template stage".
    target = contained_under_or_none(ctx.root, st["dir"])
    return st if target is not None and target.is_dir() else {}


def working_original_dir(ctx: Ctx) -> Path:
    """The corpus round 1 starts from.

    A transfer-mode root whose template-first stage passed starts from THAT
    package. Otherwise round 1 starts from the normalized working copy when
    setup made one, or the pristine original when it did not.
    """
    st = template_stage_record(ctx)
    if st:
        return ctx.root / str(st["dir"])
    return (ctx.root / "working_original"
            if ctx.state.get("working_original") == "working_original" else ctx.pristine)


def working_original_digest(ctx: Ctx):
    """The working original's VERSION DIGEST, under the corpus rule.

    Every version digest -- and the digest `materialize_a1` re-computes for the
    round-1 base -- is defined by `manifest_for_sources`, which strips the
    tracking auxiliaries and the bookkeeping-named files (`REPLACEMENT_LEDGER-
    <token>.md`, `CHANGELOG.md`, ...). Roots set up before the rules were unified
    recorded the WHOLE-TREE digest there instead, so a continue root whose source
    carried a stage's published ledger disagreed with its own byte-identical base
    copy and died with "A1_1 base/ does not match its source 'orig'".

    A recorded value that equals the tree digest of the working original (and not
    its corpus digest) is exactly that legacy recording, and resolves to the
    corpus digest here. Any OTHER disagreement returns the recorded value, so a
    working original whose documents really changed is still caught by the A1
    comparison. A missing/pruned working original falls back to the record.
    """
    st = template_stage_record(ctx)
    state = ctx.state or {}
    st_digest = st.get("digest")
    recorded = st_digest or state.get("original_digest")
    # A template-stage record's digest was produced under its OWN recorded rule
    # version. An unversioned template-stage record predates versioned
    # bookkeeping rules (legacy rule 1) and must NOT inherit the root's
    # `original_rule_version`: that root-level value can already name the
    # current rule while the template stage still carries a legacy digest
    # (F45 migration gap: original_rule_version=2, template_stage digest v1).
    # Only the root-level original digest uses `original_rule_version`.
    recorded_version = (st.get("rule_version") if st_digest
                        else state.get("original_rule_version"))
    src = working_original_dir(ctx)
    if not recorded or not src.is_dir():
        return recorded
    man = manifest_for_sources([(src, "", CORPUS_EXCLUDE_TOP)])
    if not man.get("count"):
        return recorded
    corpus = manifest_digest(man)
    if corpus != recorded:
        # Roots recorded before the process-scratch exclusion of the working
        # original stored either the whole-tree digest or the old no-exclude
        # corpus digest (which counted out/work/); a bookkeeping-classifier
        # change (versioned corpus composition, F45) similarly changed the
        # excluded set while the source bytes were untouched. Resolve those
        # legacy rules to the current corpus rule so materialize_a1 and the
        # working original stay identical; a real content change stays recorded.
        _legacy_matched = False
        for _ver in legacy_corpus_rule_versions(recorded_version):
            if manifest_digest(manifest_for_sources(
                    [(src, "", CORPUS_EXCLUDE_TOP)],
                    bookkeeping_rule_version=_ver)) == recorded:
                _legacy_matched = True
                break
        if not _legacy_matched:
            if manifest_digest(manifest_for_sources([(src, "", ())])) == recorded \
                    or corpus_tree_digest(src) == recorded:
                _legacy_matched = True
            else:
                for _ver in legacy_corpus_rule_versions(recorded_version):
                    if manifest_digest(manifest_for_sources(
                            [(src, "", ())],
                            bookkeeping_rule_version=_ver)) == recorded:
                        _legacy_matched = True
                        break
        if _legacy_matched:
            return corpus
    return recorded


def working_original_fingerprint(ctx: Ctx):
    st = template_stage_record(ctx)
    state = ctx.state or {}
    st_fp = st.get("content_fingerprint")
    recorded = st_fp or state.get("original_content_fingerprint")
    # Same provenance source rule as `working_original_digest`: the template
    # stage's own rule_version governs its fingerprint; an absent field on that
    # record is legacy (no inheritance of the root-level current version).
    recorded_version = (st.get("rule_version") if st_fp
                        else state.get("original_rule_version"))
    src = working_original_dir(ctx)
    if not recorded or not src.is_dir():
        return recorded
    live = corpus_content_set_fingerprint([(src, "", CORPUS_EXCLUDE_TOP)])
    if live and live != recorded:
        matched = False
        for _ver in legacy_corpus_rule_versions(recorded_version):
            if corpus_content_set_fingerprint(
                    [(src, "", CORPUS_EXCLUDE_TOP)],
                    bookkeeping_rule_version=_ver) == recorded:
                matched = True
                break
        if not matched:
            if corpus_content_set_fingerprint([(src, "", ())]) == recorded:
                matched = True
            else:
                for _ver in legacy_corpus_rule_versions(recorded_version):
                    if corpus_content_set_fingerprint(
                            [(src, "", ())],
                            bookkeeping_rule_version=_ver) == recorded:
                        matched = True
                        break
        if matched:
            return live
    return recorded


def _archive_template_stage_out(ctx: Ctx, sb: Path):
    """Move an existing non-empty template-stage out/ under _superseded/.

    `conform --force` / a retried stage deletes the sandbox; the accepted output
    is round 1's working original, so preserve it instead of destroying its
    provenance (F03).
    """
    out = Path(sb) / "out"
    if not out.is_dir() or out.is_symlink():
        return None
    try:
        if not any(out.iterdir()):
            return None
    except OSError:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    aside = unique_path(superseded_dir_of(ctx) / f"template_rewrite_out.{stamp}")
    try:
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out), str(aside))
    except OSError as e:
        die(f"cannot archive the existing template-first output {out} before rebuilding "
            f"({e}); nothing was deleted. Fix the archive destination and re-run.")
    print(f"[conform] archived previous template-stage output -> "
          f"{aside.relative_to(ctx.root)}/")
    # If this out/ WAS the recorded template-first stage, its record now
    # describes bytes that were moved to _superseded/: invalidate it before
    # the rebuild (ok false, no digest/fingerprint) so a failed or manual
    # rebuild never leaves state.template_stage claiming the old digest for a
    # fresh empty/partial out/ (F03/R05). The successful agent rebuild below
    # re-records it; the marker keeps its dir so that refresh can recognise it.
    recorded = (ctx.state or {}).get("template_stage")
    recorded_dir = (contained_under_or_none(ctx.root, recorded.get("dir"))
                    if isinstance(recorded, dict) else None)
    if (isinstance(recorded, dict) and recorded.get("ok")
            and recorded_dir == out.resolve()):
        ctx.state["template_stage"] = {
            "ok": False,
            "dir": out.relative_to(ctx.root).as_posix(),
            "superseded": aside.relative_to(ctx.root).as_posix(),
            "superseded_at": utcnow(),
        }
        _save = getattr(ctx, "save_state", None)
        if callable(_save):
            _save()
        print(f"[conform] invalidated the recorded template-first stage (bytes moved "
              f"to {aside.relative_to(ctx.root).as_posix()}/); it will be re-recorded "
              f"only after a successful rebuild")
    return aside


def _stage_template_rewrite_sandbox(ctx: Ctx, src: Path, templates: dict,
                                    force: bool = False) -> Path:
    """Create/refresh the template-first session sandbox (templates + source read-only)."""
    sb = ctx.root / TEMPLATE_REWRITE_DIRNAME
    # A symlinked sandbox root (e.g. a link to an EMPTY outside directory)
    # passed `exists() and not any(iterdir())` and then every write followed
    # the link outside --root (F32).
    if sb.is_symlink():
        die(f"refusing a symlinked template sandbox {sb}: its writes would land "
            f"outside --root; remove the link and re-run")
    if sb.exists() and not sb.is_dir():
        die(f"refusing the template sandbox {sb}: it exists and is not a directory")
    if sb.exists() and any(sb.iterdir()):
        if not force:
            return sb
        _archive_template_stage_out(ctx, sb)
        rmtree_force(sb)
    sb.mkdir(parents=True, exist_ok=True)
    stage_venue_template(ctx, sb)
    write_json_atomic(sb / "CONFORM_CONTEXT.json", conform_context(ctx, src))
    srcdir = sb / "source"
    srcdir.mkdir(exist_ok=True)
    _stage_source_package(srcdir, src)
    (sb / "out").mkdir(exist_ok=True)
    write_text_atomic(
        sb / PROMPT_FILE,
        apply_template_prompt(ctx, sb, srcdir, templates) + _author_placeholder_suffix(ctx),
        encoding="utf-8")
    # The venue's display rules travel with the session: the agent's own
    # `paper_docx_format.py scan --policy format_policy.json` must check the
    # same rules the pipeline's postcheck enforces.
    try:
        seed_format_policy_file(ctx, sb)
    except Exception as e:                                            # noqa: BLE001
        print(f"[template-stage] note: the venue's format policy could not be seeded "
              f"({type(e).__name__}: {e})")
        recover_stage_incident("OPTIONAL_CAPABILITY_DISABLED", "template format policy", e,
                               action="continue with the original venue inputs",
                               effect="the session may need to read the venue rules directly")
    try:
        seed_template_visuals(ctx, sb)
    except Exception as e:                                            # noqa: BLE001
        print(f"[template-stage] note: the venue template render could not be seeded "
              f"({type(e).__name__}: {e}); the prompt says to compare against venue_template/")
        recover_stage_incident("OPTIONAL_CAPABILITY_DISABLED", "template render", e,
                               action="continue with the original venue inputs",
                               effect="the session must compare with the template file directly")
    return sb


def _record_template_stage(ctx: Ctx, sb: Path, agent: str) -> dict:
    """Record a PASSED template-first stage and make it round 1's working original."""
    out = sb / "out"
    # The digest must use the SAME corpus rule materialize_a1 re-computes
    # (`manifest_for_sources`), not the whole-tree digest: the prompt requires
    # out/VISUAL_CHECK.md, which that rule strips as bookkeeping, so mixing the
    # two made every compliant stage fail the A1 digest comparison.
    ctx.state["template_stage"] = {
        "ok": True, "dir": out.relative_to(ctx.root).as_posix(),
        "digest": manifest_digest(manifest_for_sources([(out, "", CORPUS_EXCLUDE_TOP)])),
        "content_fingerprint": corpus_content_set_fingerprint([(out, "", CORPUS_EXCLUDE_TOP)]),
        "rule_version": BOOKKEEPING_RULE_VERSION,
        "agent": agent, "checked": utcnow(),
    }
    ctx.save_state()
    return ctx.state["template_stage"]


def _template_stage_attempts(ctx: Ctx, args, *, stage: str, cmd: list, build, accept):
    """Run one template-first session under rule 13's ONE retry contract.

    `build() -> Path` stages a fresh sandbox. The retry driver writes the
    previous failure summary and its full record into that sandbox.
    `accept(sb, res, rec)` returns
    `(ok, errors)` from the code-side acceptance. A failed attempt is archived to
    `runs/<id>_try<N>_failed/` BEFORE the rebuild reuses the path, and nothing
    inside it is deleted; the run is a registered stage, so `retry --run` resets
    it and every attempt lands in `stage_attempts` / `attempts_log`.

    On exhaustion the stage FAILS (the same rule the round scheduler applies): a
    template-first session that produced nothing usable is never reported as a
    skipped or passing stage.
    """
    rid = TEMPLATE_REWRITE_DIRNAME
    rec = ctx.register(rid, "template-rewrite", 0, rid, stage="template-rewrite")
    rec["write_audit"] = write_audit_policy(ctx, args, "template_audit")
    _content_retries, _harness_retries = retry_limits(
        getattr(args, "retries", DEFAULTS["retries"]))
    max_attempts = max(1, _content_retries + 1)
    harness_attempts = max(1, _harness_retries + 1)
    timeout = _timeout_seconds(args, DEFAULTS.get("timeout", 6 * 3600))
    base = getattr(args, "retry_backoff", DEFAULTS["retry_backoff"])
    cap = getattr(args, "retry_backoff_max", DEFAULTS["retry_backoff_max"])
    rec["write_retry_policy"] = {
        "retries": max_attempts - 1, "harness_retries": harness_attempts - 1,
        "retry_backoff": base, "retry_backoff_max": cap,
    }
    attempt = 0
    kind_counts = {"content": 0, "harness": 0}
    while True:
        attempt += 1
        _peek_kind = ("harness" if agent_error_is_harness(rec.get("last_error"))
                      else "content")
        _peek_used = int(kind_counts.get(_peek_kind, 0)) + 1
        _peek_limit = harness_attempts if _peek_kind == "harness" else max_attempts
        rec["status"] = "running"
        # The SAME identity counters every other stage uses: `attempts` numbers the
        # recorded session since the last reset, `attempts_done` never goes back
        # (it names the failed-attempt archive, `_try<N>_failed`), and
        # `stage_attempts` is the cumulative full-launch history.
        bump_attempt(rec)
        bump_stage_attempt(rec)
        if not rec.get("started"):
            rec["started"] = utcnow()
        ctx.save_state()
        sb = build()
        if attempt > 1 or rec.get("last_error"):
            prior = prior_failure_block(rec, sb)
            prompt = sb / PROMPT_FILE
            write_text_atomic(prompt, prior + "\n\n" + prompt.read_text(encoding="utf-8"))
        print(f"[{stage}] template-first stage: attempt {_peek_used}/{_peek_limit}")
        # `bump_attempt` ran BEFORE this session, so `next_attempt_number(rec)`
        # would label the FIRST attempt "attempt 2" while the console says 1/N
        # (F38). Pass the number this loop is actually running.
        res = _execute_attempt_in(sb, rec, cmd, timeout, attempt=attempt)
        ok, errs = accept(sb, res, rec)
        if ok:
            rec["status"] = "done"
            rec["finished"] = utcnow()
            rec["last_error"] = None
            record_attempt(ctx, rec, True, source="template postcheck")
            ctx.save_state()
            return sb, res
        rec["status"] = "failed"
        rec["last_error"] = "; ".join(str(e) for e in (errs or []))[:600] \
            or f"agent rc={res.get('rc')}"
        # A credential/auth refusal is deterministic: no retry can fix it and
        # the retry budget must not be spent (Rule 13).
        if agent_error_is_non_retryable(rec["last_error"]):
            rec["last_error"] = ("non-retryable credential/auth error -- no retry "
                                 "can change it, so the retry budget was not spent: "
                                 + clip_error_line(rec["last_error"]))
            record_attempt(ctx, rec, False, errors=errs, source="template postcheck")
            ctx.save_state()
            print(f"[{stage}] credential/auth failure -- not retrying "
                  f"(the retry budget was not spent; fix the agent's credentials, "
                  f"then `retry --run {rid}`)")
            die(f"{stage}: {rec['last_error']}", code=3)
        # Count THIS failed attempt by its own failure class; the previous
        # error must not be pre-charged before an attempt runs (F11).
        _kind, used, limit = retry_attempt_budget(
            kind_counts, rec["last_error"], max_attempts, harness_attempts)
        record_attempt(ctx, rec, False, errors=errs, source="template postcheck")
        ctx.save_state()
        print(f"[{stage}] attempt {used}/{limit} FAILED: {rec['last_error'][:240]}")
        if used < limit:
            try:
                kept = move_failed_sandbox(ctx, rec)
            except Exception as exc:                                  # noqa: BLE001
                # Refuse to rebuild over an attempt we could not archive: the
                # rebuild would delete the only copy of it (rule 13: nothing
                # inside a sandbox is removed). Same contract as
                # `revalidate_round_inputs` / `rebuild_sandbox`.
                die(f"{stage}: cannot archive the failed attempt ({exc}); it was left "
                    f"INTACT at {ctx.root / rid} (nothing was deleted) -- repair the "
                    f"archive failure and retry", code=3)
            try:
                shown = Path(kept).relative_to(ctx.root.resolve()).as_posix()
            except ValueError:                                        # pragma: no cover
                shown = str(kept)
            print(f"[{stage}] attempt {attempt} kept in {shown} "
                  f"(record session(s) in record.json; its transcript is under "
                  f"{LOGS_DIRNAME}/)")
            recover_stage_incident(
                "RETRY_ATTEMPT", stage, rec["last_error"],
                action="retry the template stage against its recorded inputs",
                effect="the previous attempt is archived and the new output must pass its checks",
                attempt=used, max_attempts=limit, outcome="retried",
            )
            wait_backoff(backoff_delay(base, attempt, cap), cap, stage, [rid], ctx)
            continue
        die(f"{stage}: the template-first stage failed after {attempt} attempt(s) -- "
        + (str(rec.get("last_error") or "no error recorded"))[:400]
        + f"; earlier attempts are archived under runs/{rid}_try<N>_failed/, and the "
        f"last one is left intact at {ctx.root / rid}", code=3)


def _ensure_template_stage_for_run(ctx: Ctx, args, *, agent_command=None,
                                   agent_label=None) -> bool:
    """TRANSFER/INIT MODES: conform the submission to the journal's rules FIRST.

    Returns True when the stage exists/was run, and False when it was skipped
    by `--no-template-stage`, so a conform-only `run` can report "not
    applicable" instead of "pending". A venue with no official template, or
    a source with no .docx, still runs the guideline/convention fallback.

    With an official Word template the stage is the template-first session
    (`conform --agent`): copy the template, replace its placeholders. Without
    one, `init` still runs it, falling back to the journal's own author
    guidelines and then to established academic convention. Its code-side
    postcheck gates the whole run, and a passing package becomes round 1's
    working original (the a1 base, the field's `original` view and every
    `vs_original` comparison read it). `--no-template-stage` opts out. `init`
    and transfer both run it even when no applicable Word template ships,
    using target-journal guidelines and academic convention in the source's
    native format. Transfer then feeds the decision letter into the rounds.
    """
    if template_stage_record(ctx):
        require_conform_context(ctx, ctx.root / TEMPLATE_REWRITE_DIRNAME, ctx.pristine)
        ensure_conform_quality(ctx.root / TEMPLATE_REWRITE_DIRNAME, args, verify_only=True,
                               command=agent_command)
        print("[run] template-first stage: already recorded (state.json)")
        # BACKFILL: a root whose stage was recorded before the stage-time hook
        # existed (or one where the process died between recording and tracking)
        # still gets the copies -- the call is idempotent and keeps a fresh
        # entry, so it costs one digest pass, never an agent or a comparison.
        maybe_track_template_stage(ctx, ctx.root / TEMPLATE_REWRITE_DIRNAME)
        return True
    if bool(getattr(args, "no_template_stage", False)):
        print("[run] template-first stage: skipped by --no-template-stage")
        return False
    mode = journal_mode_of(ctx)
    templates = conform_templates_for_source(ctx, ctx.pristine)
    if not templates:
        print("[run] template-first stage: no applicable Word template -- conforming to "
              "the journal's own author guidelines, then to academic convention")
    # `--manual` names a session the operator fills in; otherwise the
    # harness/model pair (or an explicit --agent-cmd) labels an automated one.
    # The legacy --agent shortcut is gone.
    # `--manual` is the run flag; `conform --agent manual` (and an older direct
    # caller) still names the same staging-only session on `args.agent`.
    manual_requested = bool(getattr(args, "manual", False)
                            or str(getattr(args, "agent", "") or "").strip() == "manual")
    agent = agent_label or ("manual" if manual_requested
                            else "the model/harness pair")
    sb = ctx.root / TEMPLATE_REWRITE_DIRNAME
    if (sb / WRITE_QUALITY_DIR / "RECHECK").is_file():
        require_conform_context(ctx, sb, ctx.pristine)
        ensure_conform_quality(sb, args, command=agent_command)
        report = template_rewrite_postcheck(sb, ctx.pristine, templates, policy=format_policy_of(ctx))
        if not report["ok"]:
            die("conform did not pass its postcheck: " + "; ".join(report["errors"])[:400])
        rec = ctx.run(TEMPLATE_REWRITE_DIRNAME)
        if rec is not None:
            rec.update(status="done", last_error=None, finished=utcnow())
        _record_template_stage(ctx, sb, agent)
        maybe_track_template_stage(ctx, sb)
        return True
    if (agent == "manual" or manual_requested) and sb.is_dir() and any(sb.iterdir()) \
            and (sb / PROMPT_FILE).is_file():
        # Re-entering the stage by hand CHECKS the session the operator filled
        # (`--manual` told them to do exactly that); an explicit --agent-cmd is
        # the independent auditor of those bytes. Rebuilding it with force=True
        # deleted the hand-filled out/ and never recorded the stage, so `run`
        # looped forever and the operator's work was lost.
        require_conform_context(ctx, sb, ctx.pristine)
        ensure_conform_quality(sb, args, command=agent_command)
        report = template_rewrite_postcheck(sb, ctx.pristine, templates,
                                            policy=format_policy_of(ctx))
        report.update({"venue": venue_id_of(ctx), "source": str(ctx.pristine), "sandbox": str(sb),
                       "agent": "manual", "agent_rc": None})
        write_json_atomic(ctx.reports_dir / "template_rewrite.json", report)
        cov = report.get("coverage") or {}
        print(f"[run] template-first stage: checked the existing session {sb}: coverage "
              f"{cov.get('covered', 0)}/{cov.get('checked', 0)} "
              f"({cov.get('ratio', 0.0):.0%}), template guide sentences left "
              f"{len(report.get('template_prose_left') or [])}")
        if not report.get("ok"):
            die(f"{mode} mode conforms the submission before any other stage: fill "
                f"{sb / 'out'} using {sb / PROMPT_FILE}, then re-run `run` (or check it with "
                f"`conform --root {shlex.quote(str(ctx.root))} --agent manual`). Its postcheck still reports: "
                + "; ".join(report["errors"])[:400])
        ensure_conform_quality(sb, args, verify_only=True, command=agent_command)
        rec_stage = _record_template_stage(ctx, sb, "manual")
        print(f"[run] template-first stage: PASSED -- coverage "
              f"{report['coverage']['covered']}/{report['coverage']['checked']} "
              f"({report['coverage']['ratio']:.0%}), round 1 now starts from "
              f"{rec_stage['dir']} (digest {str(rec_stage['digest'])[:12]})")
        maybe_track_template_stage(ctx, sb)
        return True
    sb = _stage_template_rewrite_sandbox(ctx, ctx.pristine, templates, force=True)
    action = ("copy the journal's templates, replace their placeholders with this submission's "
              "content" if templates else
              "re-author the whole package to the journal's guidelines and academic convention")
    print(f"[run] template-first stage: {sb} ({action})")
    if agent == "manual":
        die(f"{mode} mode conforms the submission before any other stage: fill {sb / 'out'} "
            f"using {sb / PROMPT_FILE}, then re-run `run` (or check it with "
            f"`conform --root {shlex.quote(str(ctx.root))} --agent manual`)")
    cmd = agent_command
    if not cmd:
        # The caller resolved no command: build the pair's command here (the
        # legacy --agent preset path is gone).
        _t_h = agent_choice(getattr(args, "agent_harness", None)
                            or os.environ.get("PAPER_AGENT_HARNESS", ""))
        _t_m = getattr(args, "agent_model", None) or os.environ.get("PAPER_AGENT_MODEL") or ""
        _t_h, _t_m = _agent_pair_from_options(_t_h or None, _t_m or None)
        agent = agent_selection_label(_t_h, _t_m)
        cmd = resolve_agent_model_cmd(
            _t_h, _t_m, getattr(args, "agent_cmd", None),
            api_key_env="PAPER_AGENT_MODEL_API_KEY")
    def _build():
        return _stage_template_rewrite_sandbox(ctx, ctx.pristine, templates, force=True)

    def _accept(sb: Path, res: dict, rec: dict):
        print(f"[run] template-first stage: agent {agent} rc={res.get('rc')} in "
              f"{res.get('dur', 0):.0f}s (log: {res.get('log')})")
        if res.get("error") or res.get("rc") != 0:
            return False, ["conform writer/audit failed: "
                           + str(res.get("error") or res.get("rc"))]
        if rec.get("write_audit") != "off":
            quality_problem = write_quality_problem(sb, "template-rewrite", rec)
            if quality_problem:
                return False, ["conform acceptance blocked: " + quality_problem]
        report = template_rewrite_postcheck(sb, ctx.pristine, templates,
                                            policy=format_policy_of(ctx))
        report.update({"venue": venue_id_of(ctx), "source": str(ctx.pristine), "sandbox": str(sb),
                       "agent": agent, "agent_rc": res.get("rc")})
        write_json_atomic(ctx.reports_dir / "template_rewrite.json", report)
        if not report.get("ok"):
            return False, ["the template-first stage did not pass its postcheck: "
                           + "; ".join(report["errors"])[:400]]
        return True, []

    sb, res = _template_stage_attempts(ctx, args, stage="run", cmd=cmd,
                                       build=_build, accept=_accept)
    report = read_json(ctx.reports_dir / "template_rewrite.json", lenient=True) or {}
    ensure_conform_quality(sb, args, verify_only=True, command=agent_command)
    rec_stage = _record_template_stage(ctx, sb, agent)
    _coverage = report.get("coverage") if isinstance(report, dict) else None
    if isinstance(_coverage, dict):
        print(f"[run] template-first stage: PASSED -- coverage "
              f"{_coverage.get('covered')}/{_coverage.get('checked')} "
              f"({float(_coverage.get('ratio') or 0):.0%}), round 1 now starts from "
              f"{rec_stage['dir']} (digest {str(rec_stage['digest'])[:12]})")
    else:
        # A corrupted report is a stage DIAGNOSTIC, not a TypeError after the
        # template stage already ran (F117).
        print("[run] template-first stage: PASSED, but reports/template_rewrite.json is "
              "malformed (no coverage block); coverage not reported")
    maybe_track_template_stage(ctx, sb)
    return True


def default_template_package_source(ctx: Ctx):
    """The package `conform` rebuilds when no --source is given.

    The published final package when the root has one
    (`corpus_<root dir name>/`), else the most recent complete
    round's `round<r>_winner/`, else None.
    """
    fin = ctx.root / final_clean_dirname(ctx.root)
    if fin.is_dir() and any(fin.iterdir()):
        return fin
    rounds = sorted((int(k) for k in (ctx.state.get("rounds") or {})
                     if str(k).isascii() and str(k).isdecimal()), reverse=True)
    for r in rounds:
        w = ctx.root / f"round{r}_winner"
        if w.is_dir() and any(w.iterdir()):
            return w
    return None


def _template_rewrite_session(ctx: Ctx, args, src: Path, templates: dict) -> None:
    """`conform --agent`: one LLM session that conforms the package.

    The sandbox mirrors the pipeline's stages: the venue's templates are staged
    READ-ONLY, the source package is copied read-only beside them, and the prompt
    tells the agent to copy a template and replace its placeholders with the
    source content; a venue with no official template falls back to its author
    guidelines and academic convention. The postcheck verifies the outcome
    code-side (template guide prose gone, source content covered, template
    styles still present) and the report lands in the root's reports/.
    """
    templates = conform_templates_for_source(ctx, src)
    agent = str(getattr(args, "agent", None) or "").strip()
    sb = ctx.root / TEMPLATE_REWRITE_DIRNAME
    if sb.is_dir() and any(sb.iterdir()) and not bool(getattr(args, "force", False)) \
            and (sb / "out").is_dir() and (sb / PROMPT_FILE).is_file():
        # Re-running `--agent manual` on an existing session CHECKS it: the
        # operator (or an agent run by hand) has filled out/, and this invocation
        # reports the code-side verdict instead of wiping the work.
        require_conform_context(ctx, sb, src)
        ensure_conform_quality(sb, args)
        report = template_rewrite_postcheck(sb, src, templates,
                                            policy=format_policy_of(ctx))
        report.update({"venue": venue_id_of(ctx), "source": str(src), "sandbox": str(sb),
                       "agent": "manual", "agent_rc": None})
        write_json_atomic(ctx.reports_dir / "template_rewrite.json", report)
        cov = report.get("coverage") or {}
        print(f"[conform] checked the existing session {sb}: "
              f"coverage {cov.get('covered', 0)}/{cov.get('checked', 0)} "
              f"({cov.get('ratio', 0.0):.0%}), template guide sentences left "
              f"{len(report.get('template_prose_left') or [])}, headers/footers "
              f"{'ok' if not any('headers/footers' in e for e in report['errors']) else 'MISSING'}")
        if not report["ok"]:
            die("the template-first rewrite did not pass its postcheck: "
                + "; ".join(report["errors"])[:400])
        ensure_conform_quality(sb, args, verify_only=True)
        print("[conform] the package in out/ passed the code-side postcheck")
        # The stage is finished the moment its postcheck passes: the tracked
        # copies of the conformed package are written beside out/ now, not at
        # round close (the run's round-close pass keeps this entry).
        maybe_track_template_stage(ctx, sb)
        # In transfer/init the conform stage is part of the RUN: a passing check
        # records it so the next `run` starts round 1 from out/ instead of
        # rebuilding (and losing) the session. The standalone `continue`-mode
        # session stays a staging aid: nothing is recorded there.
        _current_stage = template_stage_record(ctx)
        _current_stage_dir = contained_under_or_none(
            ctx.root, (_current_stage or {}).get("dir"))
        if journal_mode_of(ctx) in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_INIT) \
                and (not _current_stage
                     or _current_stage_dir == (sb / "out").resolve()):
            # The check above ran against THIS session's `source/`, which a
            # `conform --source X` may have staged from ANY package. The RUN's
            # gate is defined against the root's own submission, so re-verify
            # that contract before adopting out/ as round 1's working original:
            # recording a foreign package would silently replace the original
            # the a1 base and every later vs_original comparison read.
            run_report = template_rewrite_postcheck(sb, ctx.pristine, templates,
                                                    policy=format_policy_of(ctx))
            if run_report.get("ok"):
                rec_stage = _record_template_stage(ctx, sb, "manual")
                print(f"[conform] recorded as the template-first stage: round 1 now starts from "
                      f"{rec_stage['dir']} (digest {str(rec_stage['digest'])[:12]})")
            else:
                print(f"[conform] NOT recorded as this root's template-first stage: the session "
                      f"conforms its own source/, not the root's submission ({ctx.pristine}); "
                      f"its postcheck against the root reports: "
                      + "; ".join(run_report.get("errors") or [])[:300])
        return
    def _stage_session() -> Path:
        """Stage a FRESH session sandbox; a retry's prompt carries the failure."""
        nonlocal sb, src
        if sb.is_symlink():
            die(f"refusing a symlinked session sandbox {sb}: its writes would land "
                f"outside --root; remove the link and re-run")
        if sb.exists() and not sb.is_dir():
            die(f"refusing the session sandbox {sb}: it exists and is not a directory")
        if sb.exists() and any(sb.iterdir()):
            if not bool(getattr(args, "force", False)):
                die(f"{sb} exists and is not empty: pass --force to rebuild the session sandbox")
            if is_within(Path(src), sb):
                # `conform` defaults `--source` to the session's own read-only
                # `source/` copy when the root has no corpus_<root>/winner
                # (that is what makes the run banner's check command work). The
                # rebuild deletes the sandbox BEFORE re-staging, so staging from a
                # path inside it would silently produce an EMPTY session (and wipe
                # the operator's filled out/ for nothing). Re-stage from the root's
                # own input instead, and say so: the operator sees which package
                # the rebuilt session carries.
                print(f"[conform] note: --force rebuilds {sb} and the source {src} lives inside "
                      f"it; re-staging from the root's input {ctx.pristine} instead")
                src = ctx.pristine
            _archive_template_stage_out(ctx, sb)
            rmtree_force(sb)
        sb.mkdir(parents=True, exist_ok=True)
        stage_venue_template(ctx, sb)
        write_json_atomic(sb / "CONFORM_CONTEXT.json", conform_context(ctx, src))
        srcdir = sb / "source"
        srcdir.mkdir(exist_ok=True)
        _stage_source_package(srcdir, src)
        (sb / "out").mkdir(exist_ok=True)
        text = (apply_template_prompt(ctx, sb, srcdir, templates)
                + _author_placeholder_suffix(ctx))
        write_text_atomic(sb / PROMPT_FILE, text, encoding="utf-8")
        try:
            # Best-effort: the rendered template pages let the agent compare
            # visually. A missing or slow renderer must never block the session
            # setup -- the prompt falls back to the venue_template/ file itself.
            seed_template_visuals(ctx, sb)
        except Exception as e:                                    # noqa: BLE001
            print(f"[conform] note: the venue template render could not be seeded "
                  f"({type(e).__name__}: {e}); the prompt tells the agent to compare against "
                  f"venue_template/ instead")
        print(f"[conform] template-first session sandbox: {sb}")
        print(f"[conform] prompt: {sb / PROMPT_FILE}  (copy the journal templates, then "
              f"replace every placeholder with the source content)")
        print(f"[conform] templates staged read-only: "
              + ", ".join(Path(v).name for v in sorted(templates.values())))
        print(f"[conform] source package (read-only): {src}")
        return sb

    if agent == "manual":
        _stage_session()
        print(f"[conform] manual mode: run the prompt yourself and fill {sb / 'out'}, "
              f"then re-run `conform --root {shlex.quote(str(ctx.root))} --agent manual` to CHECK it "
              f"(the postcheck reads {sb / 'out'})")
        return
    cmd = resolve_agent_cmd(agent, getattr(args, "agent_cmd", None))

    def _accept(session: Path, res: dict, rec: dict):
        print(f"[conform] agent: {agent} rc={res.get('rc')} in {res.get('dur', 0):.0f}s "
              f"(log: {res.get('log')})")
        if res.get("error"):
            print(f"[conform] WARNING: {res['error']}")
        if res.get("error") or res.get("rc") != 0:
            return False, ["conform writer/audit failed: "
                           + str(res.get("error") or res.get("rc"))]
        if rec.get("write_audit") != "off":
            quality_problem = write_quality_problem(session, "template-rewrite", rec)
            if quality_problem:
                return False, ["conform acceptance blocked: " + quality_problem]
        post = template_rewrite_postcheck(session, src, templates,
                                          policy=format_policy_of(ctx))
        if not post.get("ok"):
            return False, ["the template-first rewrite did not pass its postcheck: "
                           + "; ".join(post.get("errors") or [])[:400]]
        return True, []

    sb, res = _template_stage_attempts(ctx, args, stage="conform", cmd=cmd,
                                       build=_stage_session, accept=_accept)
    report = template_rewrite_postcheck(sb, src, templates,
                                        policy=format_policy_of(ctx))
    report.update({"venue": venue_id_of(ctx), "source": str(src), "sandbox": str(sb),
                   "agent": agent, "agent_rc": res.get("rc")})
    write_json_atomic(ctx.reports_dir / "template_rewrite.json", report)
    write_text_atomic(
        ctx.reports_dir / "template_rewrite.md",
        "# Template-first rewrite\n\n"
        + f"- venue: `{report['venue']}`\n- source: `{report['source']}`\n"
        + f"- sandbox: `{report['sandbox']}`\n- agent: `{report['agent']}` "
          f"(rc={report.get('agent_rc')})\n"
        + f"- documents: {', '.join(report['documents'])}\n"
        + f"- coverage: {report['coverage']['covered']}/{report['coverage']['checked']} "
          f"({report['coverage']['ratio']:.0%}) source paragraph(s) found verbatim\n"
        + f"- template guide sentences left: {len(report['template_prose_left'])}\n"
        + ("\n".join("- ERROR: " + e for e in report["errors"])
           + "\n" if report["errors"] else "- errors: none\n")
        + ("\n".join("- WARNING: " + w for w in report["warnings"])
           + "\n" if report["warnings"] else ""))
    print(f"[conform] coverage: {report['coverage']['covered']}/"
          f"{report['coverage']['checked']} ({report['coverage']['ratio']:.0%}) source "
          f"paragraph(s) verbatim; template guide sentences left: "
          f"{len(report['template_prose_left'])}")
    print(f"[conform] report: {(ctx.reports_dir / 'template_rewrite.md')}")
    if not report["ok"]:
        die("the template-first rewrite did not pass its postcheck: "
            + "; ".join(report["errors"])[:400])
    ensure_conform_quality(sb, args, verify_only=True)
    print("[conform] the package in out/ passed the code-side postcheck; it is NOT yet "
          "judged: run the guided-review/revise stages (or a full `run`) when you want it in the round.")
    # A forced rebuild of a root that ALREADY recorded its template-first stage
    # must refresh that record (digest/fingerprint) once the rebuilt out/ passes
    # against the root's own submission; otherwise state.template_stage keeps
    # the old digest beside the new bytes (F03).
    _current_raw = (ctx.state or {}).get("template_stage")
    _current_stage_dir = (contained_under_or_none(ctx.root, _current_raw.get("dir"))
                          if isinstance(_current_raw, dict) else None)
    if isinstance(_current_raw, dict) and _current_stage_dir == (sb / "out").resolve():
        _run_report = template_rewrite_postcheck(sb, ctx.pristine, templates,
                                                 policy=format_policy_of(ctx))
        if _run_report.get("ok"):
            rec_stage = _record_template_stage(ctx, sb, agent)
            print(f"[conform] refreshed the recorded template-first stage: round 1 now "
                  f"starts from {rec_stage['dir']} (digest {str(rec_stage['digest'])[:12]})")
        else:
            print(f"[conform] NOT refreshing the recorded template-first stage: the session "
                  f"conforms its own source/, not the root's submission ({ctx.pristine}); "
                  f"its postcheck against the root reports: "
                  + "; ".join(_run_report.get("errors") or [])[:300])
    maybe_track_template_stage(ctx, sb)

def cmd_apply_template(args) -> None:
    """Rebuild a whole submission package inside the venue's Word templates."""
    ctx = Ctx(Path(args.root))
    ctx.load()
    # `conform` re-runs the template stage, whose document set and postcheck
    # measure the package: the declared roles must be installed here too, or the
    # name heuristics decide which files conform re-houses.
    install_document_roles(ctx)
    refuse_broken_document_roles(ctx, "conform")
    with ctx.lock("conform"):
        templates = venue_word_templates(ctx)
        agent_mode = bool(str(getattr(args, "agent", None) or "").strip())
        if not templates and not agent_mode:
            die(f"the venue {venue_id_of(ctx)!r} ships no official Word template, so there is "
                f"nothing to rebuild from: put the journal's .docx (main + supplementary) under "
                f"{ctx.root}/venue_profiles/{venue_id_of(ctx)}{VENUE_OFFICIAL_SUFFIX}/ and re-run "
                f"`build-venue-templates`/`setup`")
        if not templates:
            print(f"[conform] note: the venue {venue_id_of(ctx)!r} ships no official Word template; "
                  f"the agent session follows the journal's own author guidelines, then academic "
                  f"convention")
        src = Path(args.source).expanduser() if args.source else default_template_package_source(ctx)
        if src is None:
            # A staged transfer/init session is checked against its OWN read-only
            # `source/` copy: `conform --root ... --agent manual` (the check the run
            # banner names) had no package to resolve on a root that has not
            # finished a round yet, so the advertised check could never run.
            staged = ctx.root / TEMPLATE_REWRITE_DIRNAME / "source"
            if staged.is_dir() and any(staged.iterdir()):
                src = staged
        if src is None:
            die("no package to rebuild: the root has no corpus_<root name>/ and no "
                "completed round's round<r>_winner/ -- name one with --source <dir>")
        prof = venue_profile_of(ctx, required=False)
        journal = journal_of(ctx) or (prof.default_journal if prof is not None else "")
        print(f"[conform] venue: {venue_id_of(ctx)}"
              + (f" ({journal})" if journal else " (no journal configured)"))
        if str(getattr(args, "agent", None) or "").strip():
            _template_rewrite_session(ctx, args, src, templates)
            return
        dest = Path(args.dest).expanduser() if args.dest else ctx.root / TEMPLATE_PACKAGE_DIRNAME
        # `--force` recursively deletes THE DESTINATION. Protect the pipeline root:
        # the only destination inside it that may be replaced is the default
        # `<root>/template_package/`; an explicit `--dest <root>` (the confirmed
        # repro) or any other root-owned directory is refused before the deletion.
        protect = () if dest.resolve() == (ctx.root / TEMPLATE_PACKAGE_DIRNAME).resolve() \
            else (ctx.root,)
        report = rebuild_package_from_templates(templates, src, dest, force=bool(args.force),
                                                containers=venue_containers(ctx),
                                                manuscript_names=article_type_manuscript_names(ctx),
                                                protected=protect)
        if not report.get("ok"):
            if report.get("error"):
                die(report["error"])
            die("the rebuild left files un-restyled: " + ", ".join(report.get("failed") or []))
        print(f"[conform] rebuilt {report['documents_rebuilt']} document(s) and copied "
              f"{report['files_copied']} other file(s):")
        for f in report["files"]:
            if f["kind"] == "docx-rebuilt":
                print(f"  [docx] {f['file']}  (template: {Path(str(f.get('template') or '')).name}, "
                      f"text preserved={f.get('text_unchanged')}, "
                      f"headings retagged={len(f.get('headings_retagged') or [])})")
        print(f"[conform] package: {report['dest']}")
        print(f"[conform] report:  {report['dest']}.template_report.md "
              f"(+ .json; written BESIDE the package, never inside it)")
        print(f"[conform] the source package is untouched; every rebuilt document's text is "
              f"proven byte-identical to its source ({DOCX_FORMAT_MODULE} self-verification)")


def cmd_build_venue_templates(args) -> None:
    """Generate the pinned structure-only template pack from a venue's exemplars."""
    vid = str(getattr(args, "venue", None) or "").strip().lower()
    if not vid:
        die("build-venue-templates needs --venue <id>", code=2)
    _pd = getattr(args, "profiles_dir", None)
    if _pd:
        # add-venue refuses a symlinked --profiles-dir before resolving it;
        # build-venue-templates writes `<dir>/<venue>.templates/` and must apply
        # the same gate (F57).
        _dest = Path(_pd).expanduser()
        if _dest.is_symlink():
            die(f"build-venue-templates: refusing symlinked --profiles-dir {_dest}: "
                f"writes would land outside the named venue store", code=1)
        try:
            _refuse_symlinked_parent(_dest)
        except OSError as e:
            die(f"build-venue-templates: {e}", code=1)
    report = build_venue_templates(vid, root=getattr(args, "root", None),
                                   profiles_dir=getattr(args, "profiles_dir", None),
                                   exemplar_dir=getattr(args, "exemplars", None))
    if not report.get("exemplars") and not report.get("official"):
        looked = report.get("looked") or [
            str(d) for d in venue_exemplar_dirs(vid, getattr(args, "root", None))]
        print(f"[build-venue-templates] venue {vid}: no readable official template and no "
              f"readable exemplars"
              + (f" (looked under {', '.join(looked)})" if looked else ""))
        for s in report.get("skipped") or []:
            print(f"  - skipped {s['file']}: {s['why']}")
        store = (Path(getattr(args, "profiles_dir", None)).resolve()
                 if getattr(args, "profiles_dir", None)
                 else venue_profiles_write_dir(getattr(args, "root", None)))
        print(f"  put OA article transcriptions in {store}/{vid}{VENUE_EXEMPLAR_SUFFIX}/ "
              f"and/or the journal's unzipped template files in "
              f"{store}/{vid}{VENUE_OFFICIAL_SUFFIX}/ and re-run")
        raise SystemExit(2)
    print(f"[build-venue-templates] venue {vid}: {report.get('official', 0)} official template "
          f"file(s), {report['exemplars']} exemplar(s) -> {report['pack']}")
    if report.get("official_archives") and not report.get("official"):
        print(f"[build-venue-templates] WARNING: {len(report['official_archives'])} archive(s) "
              f"are present but no extracted template file was parsed -- UNZIP the archive(s) "
              f"({', '.join(report['official_archives'])}) and re-run")
    print(f"[build-venue-templates] skeleton sections: "
          + (", ".join(report["norm_sections"]) or "(none detected)"))
    if report.get("mandatory_sections"):
        print(f"[build-venue-templates] MANDATORY (official): "
              + ", ".join(report["mandatory_sections"]))
    for s in report.get("skipped") or []:
        print(f"[build-venue-templates] skipped {s['file']}: {s['why']}")
    print(f"[build-venue-templates] files: {', '.join(report['files'])}; "
          f"every input and output is sha256-pinned in {VENUE_PACK_MANIFEST}")
    _build_root = getattr(args, "root", None)
    if _build_root and report.get("pack"):
        # The pack is written inside the venue store; when that is the root's
        # frozen venue_profiles/ bundle, re-record its digest (F103).
        _refresh_venue_module_digest(_build_root, Path(report["pack"]).parent)


def _refresh_venue_module_digest(root, dest) -> bool:
    """Re-record `venue_profiles` in the root's frozen-module manifest.

    `add-venue --root` publishes into `<root>/venue_profiles/` -- the frozen
    bundle `setup` recorded a digest for. Leaving the old digest made the next
    `status` report the root as tampered with (and offered `sync-code`, which
    would overwrite the just-published profile). `set-venue` re-records the
    digest at its install site; this is the equivalent for add-venue and
    build-venue-templates (F103).
    """
    root = Path(root).resolve()
    if Path(dest).resolve() != (root / VENUE_PROFILES_DIRNAME).resolve():
        return False
    state_path = root / "state.json"
    if not os.path.lexists(state_path):
        return False

    def _apply() -> bool:
        st, _problem = load_state_file(state_path)
        if not isinstance(st, dict):
            return False
        pipeline = st.get("pipeline")
        if not isinstance(pipeline, dict):
            return False
        modules = dict(pipeline.get("modules") or {})
        modules[VENUE_PROFILES_DIRNAME] = asset_dir_digest(root, VENUE_PROFILES_DIRNAME)
        pipeline["modules"] = modules
        st["updated"] = utcnow()
        write_json_atomic(state_path, st)
        return True

    # Take the ROOT LOCK around load->mutate->write. Without it a concurrent
    # run/prune/retry that holds the lock could save its own state.json copy
    # between this read and write, and this stale snapshot then silently
    # discarded its run records (F080). When the CURRENT process already holds
    # the root lock (fetch-venue-templates holds it across its template writes),
    # apply under that held lock instead of re-acquiring it.
    _holder = _root_lock_holder(root)
    if _holder and _holder[0] == os.getpid():
        return _apply()
    ctx = Ctx(root, strict_venue=False)
    with ctx.lock("venue-module-digest"):
        return _apply()


def _report_existing_venue(vid: str, matches: list) -> None:
    """Name the existing profile a duplicate `add-venue` request reuses.

    This is a READ-ONLY outcome: nothing was downloaded, no profile was
    rewritten and no staging sandbox exists. The operator gets the exact id to
    select and the two ways forward (reuse, or rebuild with
    `--force-rebuild-profile`).
    """
    best = matches[0]
    print(f"[add-venue] existing profile:  {best['id']} ({best['label']!r})")
    kind = {"id": "id", "label": "label", "journal": "journal name"}.get(
        best["field"], best["field"])
    how = "exact match" if best["exact"] else "one edit apart (same venue spelling)"
    print(f"[add-venue] matched by:        {kind} {best['value']!r} ({how})")
    print(f"[add-venue] profile file:      {best['path']}"
          if best.get("path") else
          "[add-venue] profile file:      (built-in rules only; there is no profile "
          "file to edit)")
    others = matches[1:]
    if others:
        print("[add-venue] other matches:     "
              + ", ".join(f"{m['id']} ({m['field']} {m['value']!r})" for m in others))
    if best["id"] != vid:
        print(f"[add-venue] note:              the requested id {vid!r} names the existing "
              f"{best['id']!r}; use that id so the store keeps ONE profile per venue")
    pack = (Path(best["path"]).parent / f"{best['id']}{VENUE_TEMPLATE_SUFFIX}"
            if best.get("path") else None)
    if pack is None:
        print("[add-venue] template pack:     (built-in rules only; no pack is installed)")
    elif pack.is_dir():
        print(f"[add-venue] template pack:     {pack}")
    else:
        print(f"[add-venue] template pack:     not built yet -- run "
              f"`build-venue-templates --venue {best['id']}` (no download)")
    print(f"[add-venue] reuse it:          `set-venue {best['id']}` on a root, or "
          f"`setup --venue {best['id']} ...` for a new one")
    print("[add-venue] nothing was downloaded or rebuilt; pass "
          "--force-rebuild-profile to rebuild/update the profile")


def cmd_add_venue(args) -> None:
    """Create/update a venue profile and download its exemplars, with an agent."""
    vid = str(getattr(args, "venue", None) or "").strip().lower()
    if not VENUE_ID_RE.match(vid or ""):
        die(f"add-venue needs a slug venue id (letters, digits, '.', '_', '+', '-'): "
            f"got {vid!r}", code=2)
    # `common` ALWAYS sets `root` to ./paper_rounds, so treating it as a
    # pipeline root made the documented "next to this script" default
    # unreachable and silently created ./paper_rounds/venue_profiles. Only an
    # explicitly supplied --root chooses a pipeline store (F042).
    _root_given = any(a == "--root" or a.startswith("--root=")
                      for a in sys.argv[1:])
    _audit_ctx = getattr(args, "root", None) if _root_given else None
    dest_arg = Path(getattr(args, "profiles_dir", None)
                    or venue_profiles_write_dir(
                        getattr(args, "root", None) if _root_given else None)).expanduser()
    # A symlinked --profiles-dir used to be followed by `resolve()`/`mkdir` and
    # every profile/README write landed in the link's target while the command
    # reported the named store (F206). Refuse before resolving.
    if dest_arg.is_symlink():
        die(f"add-venue: refusing symlinked --profiles-dir {dest_arg}: writes would land "
            f"outside the named venue store", code=1)
    try:
        _refuse_symlinked_parent(dest_arg)
    except OSError as e:
        die(f"add-venue: {e}", code=1)
    dest = dest_arg.resolve()
    print(f"[add-venue] venue: {vid}")
    print(f"[add-venue] store: {dest}")
    # `setup`, `set-journal` and `set-venue --journal` all validate the journal
    # as ONE clean line because the prompt interpolates it verbatim. add-venue
    # interpolated the raw string, so a newline injected arbitrary instructions
    # into PROMPT.md.
    _journal_arg = str(getattr(args, "journal", None) or "")
    _journal = _validate_journal_name(_journal_arg) if _journal_arg else ""
    publish_only = bool(getattr(args, "publish_only", False)) or \
        bool(str(getattr(args, "from_sandbox", "") or "").strip())
    # AN EXISTING PROFILE IS REUSED, NOT REBUILT (2026-12-14). `add-venue`
    # downloads authoritative pages and OA exemplars with an agent and rewrites
    # the profile; doing that for a venue the store already carries under a
    # differently spelled id (`FrontiersInGenetics` vs
    # `frontiers-in-genetics`) duplicated a profile and overwrote the selected
    # one. The check is read-only and runs BEFORE the staging sandbox exists, so
    # a refused duplicate leaves the store untouched. `--force-rebuild-profile`
    # is the explicit override for a real update.
    if not publish_only and not bool(getattr(args, "force_rebuild_profile", False)):
        _existing = matching_venue_profiles(
            vid, journal=_journal,
            root=(getattr(args, "root", None) if _root_given else None),
            extra_dirs=(dest,))
        if _existing:
            _report_existing_venue(vid, _existing)
            return
    # The store is created only when this invocation will actually stage or
    # publish something: a reused profile leaves the filesystem untouched.
    dest.mkdir(parents=True, exist_ok=True)
    _add_venue_root = dest / ".add-venue"
    if _add_venue_root.is_symlink():
        die(f"add-venue: refusing symlinked staging directory {_add_venue_root}: "
            f"staging writes would land outside the venue store", code=1)
    try:
        _refuse_symlinked_parent(_add_venue_root / "_")
    except OSError as e:
        die(f"add-venue: {e}", code=1)
    if os.path.lexists(_add_venue_root) and not _add_venue_root.is_dir():
        die(f"add-venue: the staging root {_add_venue_root} is not a directory", code=1)
    if publish_only:
        from_sb = str(getattr(args, "from_sandbox", "") or "").strip()
        sb = Path(from_sb).resolve() if from_sb else latest_add_venue_sandbox(dest, vid)
        if sb is None or not sb.is_dir():
            die(f"add-venue --publish-only: no staged sandbox found under "
                f"{dest / '.add-venue'} for {vid!r}; pass --from-sandbox DIR")
        print(f"[add-venue] publish-only: staging sandbox {sb}")
    else:
        # Microseconds plus a short random suffix: a second-resolution stamp let
        # two add-venue sessions for one id in the same second share (and
        # overwrite) one staging directory.
        stamp = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
                 + "-" + os.urandom(3).hex())
        sb = dest / ".add-venue" / f"{vid}-{stamp}"
        sb.mkdir(parents=True, exist_ok=True)
        _av_profile = str(getattr(args, "execution_profile",
                                  EXECUTION_PROFILE_DEFAULT)
                          or EXECUTION_PROFILE_DEFAULT).lower()
        _profile_explicit = any(
            a == "--execution-profile" or a.startswith("--execution-profile=")
            for a in sys.argv[1:])
        if _root_given and not _profile_explicit:
            try:
                _pcfg = read_json(Path(args.root) / "pipeline_config.json",
                                  revive=False, lenient=True)
                if isinstance(_pcfg, dict) and str(_pcfg.get("execution_profile") or "").strip():
                    _av_profile = str(_pcfg.get("execution_profile")).strip().lower()
            except Exception:                                     # noqa: BLE001
                pass
        prompt = add_venue_prompt(vid, dest, journal=_journal,
                                  article_type=str(getattr(args, "article_type", None) or ""),
                                  want_download=not bool(getattr(args, "no_download", False)),
                                  sandbox=sb, execution_profile=_av_profile)
        write_text_atomic(sb / PROMPT_FILE, prompt, encoding="utf-8")
        if bool(getattr(args, "no_download", False)):
            print("[add-venue] note: --no-download: the prompt asks for the profile + README row "
                  "ONLY; supply exemplars in "
                  f"{dest / (vid + VENUE_EXEMPLAR_SUFFIX)}/ and run "
                  f"`build-venue-templates --venue {vid}` when ready")
        print(f"[add-venue] prompt: {sb / PROMPT_FILE}")
        agent = str(getattr(args, "agent", None) or DEFAULTS.get("agent", "codex"))
        if agent == "manual":
            print(f"[add-venue] manual mode: run the prompt yourself, then re-run "
                  f"`add-venue {vid} --publish-only` (or `build-venue-templates --venue {vid}`) "
                  f"to validate and generate the template pack")
            return
        cmd = resolve_agent_cmd(agent, getattr(args, "agent_cmd", None))
        rec = {"id": f"add-venue_{vid}", "kind": "add-venue", "status": "running",
               "sandbox": str(sb), "round": 0,
               "write_audit": write_audit_policy(_audit_ctx, args, "add_venue_audit")}
        _content_retries, _harness_retries = retry_limits(
            getattr(args, "retries", DEFAULTS["retries"]))
        max_attempts = max(1, _content_retries + 1)
        harness_attempts = max(1, _harness_retries + 1)
        base = getattr(args, "retry_backoff", DEFAULTS["retry_backoff"])
        cap = getattr(args, "retry_backoff_max", DEFAULTS["retry_backoff_max"])
        rec["write_retry_policy"] = {
            "retries": max_attempts - 1, "harness_retries": harness_attempts - 1,
            "retry_backoff": base, "retry_backoff_max": cap,
        }
        attempt = 0
        kind_counts = {"content": 0, "harness": 0}
        while True:
            attempt += 1
            _peek_kind = ("harness" if agent_error_is_harness(rec.get("last_error"))
                          else "content")
            used = int(kind_counts.get(_peek_kind, 0)) + 1
            limit = harness_attempts if _peek_kind == "harness" else max_attempts
            if attempt > 1:
                sb = sb.parent / f"{vid}-{stamp}_try{attempt}"
                sb.mkdir()
                failure_note = prior_failure_block(rec, sb)
                rec["sandbox"] = str(sb)
                write_text_atomic(sb / PROMPT_FILE, failure_note + "\n\n" + prompt)
            res = _execute_attempt_in(sb, rec, cmd, _timeout_seconds(args, 6 * 3600))
            print(f"[add-venue] attempt {used}/{limit}: agent rc={res.get('rc')} "
                  f"in {res.get('dur', 0):.0f}s (log: {res.get('log')})")
            failure = res.get("error")
            if res.get("rc") == 0 and not failure:
                break
            rec["last_error"] = str(failure or f"agent rc={res.get('rc')}")
            if agent_error_is_non_retryable(rec["last_error"]):
                rec["last_error"] = ("non-retryable credential/auth error -- no retry "
                                     "can change it, so the retry budget was not spent: "
                                     + clip_error_line(rec["last_error"]))
                print(f"[add-venue] credential/auth failure -- not retrying "
                      f"(the retry budget was not spent; fix the agent's credentials, "
                      f"then re-run add-venue)")
                die("add-venue writer/audit failed: " + rec["last_error"])
            _kind, used, limit = retry_attempt_budget(
                kind_counts, rec["last_error"], max_attempts, harness_attempts)
            if used >= limit:
                die("add-venue writer/audit failed: " + rec["last_error"])
            recover_stage_incident(
                "RETRY_ATTEMPT", f"{vid} venue author", rec["last_error"],
                action="preserve the failed staging directory and launch a fresh author",
                effect="no venue profile has been published from this attempt",
                attempt=used, max_attempts=limit, outcome="retried",
            )
            wait_backoff(backoff_delay(base, attempt, cap), cap, "add-venue", [rec["id"]])

    # A failed/incomplete session stages a HALF-WRITTEN profile and exemplars.
    # The completion marker and PUBLISH.md used to be printed as notes only, so
    # a `status: failed` session was published and the command exited 0 (F24).
    # Refuse before anything reaches the shared store.
    marker_path = sb / "_pipeline_done.json"
    if os.path.lexists(marker_path):
        marker = read_json(marker_path, revive=False)
        status = (str(marker.get("status") or "").strip().lower()
                  if isinstance(marker, dict) else "")
        if status != "complete":
            why = (str(marker.get("error") or "").strip()
                   if isinstance(marker, dict) else "")
            die(f"add-venue: the staging sandbox's _pipeline_done.json records status "
                f"{status or 'unreadable'!r}"
                + (f" ({why})" if why else "")
                + f"; an incomplete or failed session is not published. Nothing was "
                  f"published to {dest}.", code=1)
    publish_md = sb / "PUBLISH.md"
    if os.path.lexists(publish_md):
        die(f"add-venue: the staging sandbox carries PUBLISH.md, the agent's own record of a "
            f"publish blocker; refusing to publish its partial artifacts to {dest}.", code=1)
    # The agent works in a sandbox that can only write inside itself; the
    # orchestrator publishes the staged store layout into the shared store.
    # VALIDATE BEFORE PUBLISH: a bad agent-written profile must never replace
    # the store's copy (the shipped default is read at import, so publishing an
    # invalid one could brick every later command, including the repair tools).
    staged_profile = next((r / f"{vid}{VENUE_PROFILE_SUFFIX}"
                           for r in _add_venue_staged_roots(sb)
                           if (r / f"{vid}{VENUE_PROFILE_SUFFIX}").is_file()
                           and not (r / f"{vid}{VENUE_PROFILE_SUFFIX}").is_symlink()), None)
    if staged_profile is not None:
        # Agent-written: bound the read and refuse a symlink/FIFO/oversize file
        # before validation, as every other agent artifact read does (F210).
        _staged_data = read_json(staged_profile, revive=False)
        if _staged_data is None:
            die(f"add-venue: the staged profile {staged_profile.name} is not a readable "
                f"JSON regular file within the size budget; nothing was published to "
                f"{dest}", code=1)
        try:
            VenueProfile(_staged_data, origin="add-venue", path=staged_profile)
        except (OSError, ValueError, VenueProfileError) as e:
            die(f"add-venue: the staged profile {staged_profile.name} does not validate "
                f"({e}); nothing was published to {dest}", code=1)
    # A staging may put the store's layout under `store/` (the documented
    # layout) or at the sandbox root (the legacy layout the publisher still
    # reads). Audit the bytes the publisher will actually install.
    _art_root = "store" if (sb / "store").is_dir() else "."
    if write_audit_policy(_audit_ctx, args, "add_venue_audit") == "off":
        print("[add-venue] WARNING: the venue-profile writer's audit/repair is OFF "
              "(--add-venue-audit off); the staged profile is published unaudited")
    else:
        quality_problem = write_quality_problem(sb, "add-venue", output=_art_root)
        if quality_problem:
            agent = str(getattr(args, "agent", None) or DEFAULTS.get("agent", "codex"))
            if agent == "manual" and not getattr(args, "agent_cmd", None):
                die("add-venue publication requires --agent/--agent-cmd for its independent audit")
            quality_rec = {"id": f"add-venue_{vid}", "kind": "add-venue", "round": 0}
            try:
                _wq_out = audit_write_output(
                    sb, quality_rec,
                    resolve_agent_cmd(agent, getattr(args, "agent_cmd", None)),
                    _timeout_seconds(args, 6 * 3600), output_rel=_art_root)
                if isinstance(_wq_out, dict) and _wq_out.get("status") == "blocked":
                    raise ValueError(str(_wq_out.get("error") or "blocked author work"))
                _art_root = "store"
            except (OSError, ValueError, TypeError) as exc:
                die("add-venue publication blocked: " + str(exc))
    # Bounded repair may have changed the profile: revalidate final bytes
    # before replacing any file in the shared store.
    final_profile = sb / _art_root / f"{vid}{VENUE_PROFILE_SUFFIX}"
    if not final_profile.is_file():
        die("add-venue: staged store has no profile; nothing was published")
    _final_data = read_json(final_profile, revive=False)
    if not isinstance(_final_data, (dict, list)):
        die("add-venue: repaired profile is not a readable JSON file within the byte "
            "budget; nothing was published")
    try:
        VenueProfile(_final_data, origin="add-venue audited", path=final_profile)
    except (OSError, ValueError, VenueProfileError) as exc:
        die("add-venue: repaired profile is invalid; nothing was published: " + str(exc))
    pub = publish_add_venue_staging(sb, dest, vid)
    if staged_profile is not None and pub["profile"] is None:
        # The validator accepted a profile the publisher did not find: never
        # report success with profile=MISSING (F25).
        die(f"add-venue: the staged profile {staged_profile} validated but was not "
            f"published; refusing to report success", code=1)
    print(f"[add-venue] staged artifacts published: profile={pub['profile'] or 'MISSING'}, "
          f"README={pub['readme']}, official files={pub['official_files']}, "
          f"exemplar files={pub['manuscript_files']}")
    for note in pub.get("notes") or []:
        print(f"[add-venue] staged note: {note}")
    _add_venue_root = getattr(args, "root", None)
    if _add_venue_root:
        _refresh_venue_module_digest(_add_venue_root, dest)
    if vid in BUILTIN_VENUE_PROFILES:
        try:
            _published = read_json(dest / f"{vid}{VENUE_PROFILE_SUFFIX}", revive=False)
            _builtin = BUILTIN_VENUE_PROFILES[vid]
            if (_published is not None
                    and json.dumps(_published, sort_keys=True)
                    != json.dumps(_builtin, sort_keys=True)):
                print(f"[add-venue] NOTE: {vid!r} also has a BUILT-IN fallback and the shipped "
                      f"file now differs from it. A root with NO venue_profiles/{vid}.json "
                      f"keeps the built-in rules; sync BUILTIN_VENUE_PROFILES (or delete the "
                      f"shipped file) if the update should be the default everywhere.")
        except (OSError, ValueError):
            pass
    profile_path = dest / f"{vid}{VENUE_PROFILE_SUFFIX}"
    problems = []
    if not profile_path.is_file():
        problems.append(f"{profile_path.name} was not written")
    else:
        try:
            _published = read_json(profile_path, revive=False)
            if _published is None:
                problems.append(f"{profile_path.name} is not a readable JSON regular file "
                                f"within the size budget")
            else:
                VenueProfile(_published, origin="add-venue", path=profile_path)
        except (OSError, ValueError, VenueProfileError) as e:
            problems.append(f"{profile_path.name} does not validate: {e}")
    readme = dest / "README.md"
    if readme.is_file():
        _readme_text = read_text_bounded(readme)
        if _readme_text is None:
            problems.append(f"{readme.name} could not be read as a regular file for the "
                            f"post-publish row check")
        elif not any(_readme_has_venue_row(ln, vid)
                     for ln in _readme_text.splitlines()):
            # A substring test accepted any mention of the id, so a README with
            # no row for the venue was reported as fine (F162).
            problems.append(f"{readme.name} has no row whose first cell is `{vid}`")
    # The store IS the venue_profiles dir here: the exemplar corpus sits next to
    # the profile, not under another venue_profiles/ level.
    ex_dir = dest / f"{vid}{VENUE_EXEMPLAR_SUFFIX}"
    n_exemplars = len(_exemplar_files(ex_dir)) if ex_dir.is_dir() else 0
    off_dir = dest / f"{vid}{VENUE_OFFICIAL_SUFFIX}"
    n_official = len(_exemplar_files(off_dir)) if off_dir.is_dir() else 0
    if problems:
        print("[add-venue] PROBLEMS:")
        for p in problems:
            print(f"  - {p}")
    if n_exemplars == 0 and n_official == 0:
        print(f"[add-venue] WARNING: neither official templates ({off_dir}) nor exemplars "
              f"({ex_dir}) landed; the template pack was NOT generated "
              f"(the profile part still stands)")
        raise SystemExit(1 if problems else 0)
    report = build_venue_templates(vid, profiles_dir=dest)
    print(f"[add-venue] templates: {report.get('pack')} "
          f"({report.get('official', 0)} official template file(s), "
          f"{report.get('exemplars')} exemplar(s)"
          + (f"; class: {report['documentclass']}" if report.get("documentclass") else "")
          + f"; sections: {', '.join(report.get('norm_sections') or []) or '(none detected)'})")
    if report.get("official_archives") and not report.get("official"):
        print(f"[add-venue] WARNING: {len(report['official_archives'])} official template "
              f"archive(s) landed but no extracted file was parsed -- UNZIP them "
              f"({', '.join(report['official_archives'])}) and re-run "
              f"`build-venue-templates --venue {vid}`")
    if report.get("mandatory_sections"):
        print(f"[add-venue] MANDATORY sections (official template): "
              f"{', '.join(report['mandatory_sections'])}")
    if _add_venue_root:
        # The template pack lands inside <root>/venue_profiles/ too, so record
        # the final digest AFTER it is built as well (F103).
        _refresh_venue_module_digest(_add_venue_root, dest)
    print(f"[add-venue] the official template is AUTHORITATIVE; the recent-practice norm is "
          f"ADVISORY, and the venue profile's own guidelines win over both")
    raise SystemExit(1 if problems else 0)



def cmd_fetch_venue_templates(args) -> None:
    """Download the profile's declared official Word/LaTeX templates."""
    vid = str(getattr(args, "venue", None) or "").strip().lower()
    if not vid:
        die("fetch-venue-templates needs --venue <id>", code=2)
    _root_given = any(a == "--root" or a.startswith("--root=")
                      for a in sys.argv[1:])
    root = getattr(args, "root", None) if _root_given else None
    dest_arg = Path(getattr(args, "profiles_dir", None)
                    or venue_profiles_write_dir(root)).expanduser()
    if dest_arg.is_symlink():
        die(f"fetch-venue-templates: refusing symlinked --profiles-dir {dest_arg}",
            code=1)
    try:
        _refuse_symlinked_parent(dest_arg)
    except OSError as e:
        die(f"fetch-venue-templates: {e}", code=1)
    dest = dest_arg.resolve()
    # A root-mutating `--root` invocation must hold the root lock across the
    # template downloads/swap and the manifest refresh; otherwise a concurrent
    # run/prune can observe a half-replaced official template store, and the
    # manifest refresh took the lock only after the writes already happened
    # (F34). `--profiles-dir` without an existing root has no root lock.
    _root_path = Path(root) if root else None
    _lock_ctx = contextlib.nullcontext()
    _locked_root = False
    if _root_path is not None and _root_path.is_dir():
        _lock_ctx = Ctx(_root_path,
                        strict_venue=bool(getattr(args, "strict_venue", False))
                        ).lock("fetch-venue-templates")
        _locked_root = True
    with _lock_ctx:
        profile_path = dest / f"{vid}{VENUE_PROFILE_SUFFIX}"
        try:
            if profile_path.is_file():
                data = read_json(profile_path, revive=False)
                if not isinstance(data, dict):
                    die(f"fetch-venue-templates: profile {profile_path} is not readable JSON",
                        code=1)
                profile = VenueProfile(data, origin=str(profile_path), path=profile_path)
            else:
                profile = load_venue_profile(vid, root=root)
        except (OSError, ValueError, VenueProfileError) as e:
            die(f"fetch-venue-templates: cannot read profile for {vid!r}: {e}", code=1)
        cache_dir = None
        if not bool(getattr(args, "no_cache", False)):
            cache_dir = Path(os.environ.get("XDG_CACHE_HOME")
                             or (Path.home() / ".cache")) / "paper-refine" / "venue-templates"
        result = fetch_official_templates(
            vid, dest, profile, refresh=bool(getattr(args, "refresh", False)),
            timeout=int(getattr(args, "timeout", 40) or 40),
            cache_dir=cache_dir,
            download=not bool(getattr(args, "offline", False)))
        print(f"[fetch-venue-templates] venue: {vid}")
        print(f"[fetch-venue-templates] status: {result.get('status')}")
        if result.get("official_dir"):
            print(f"[fetch-venue-templates] official: {result['official_dir']} "
                  f"({result.get('official_files', 0)} file(s))")
        if result.get("pack"):
            print(f"[fetch-venue-templates] pack: {result['pack']}")
        for err in result.get("errors") or []:
            print(f"[fetch-venue-templates] error: {err}")
        if result.get("status") == "no_urls":
            print("[fetch-venue-templates] the profile declares no sources.word_templates / "
                  "sources.latex_templates URL; add the journal's template URL(s) first")
        if root:
            with contextlib.suppress(Exception):
                _refresh_venue_module_digest(root, dest)
        if result.get("errors") or result.get("status") in (
                "failed", "partial", "partial-failed", "disabled"):
            raise SystemExit(1)

def cmd_set_cold_start_review(args) -> None:
    """Set (or show) the COLD-START REVIEW policy of an existing root.

    "on" plans one extra independent session per full-scope round (see
    `--cold-start-review`); "off" is the off switch. The change takes effect for
    rounds whose review has not been materialized yet -- a round already in
    flight keeps the plan it started with, and a finished probe run keeps its
    record. Like every plan-shaping policy, it refuses to change a root that
    already has run records unless `--force` is given.
    """
    ctx = Ctx(_venue_command_root(args, "set-cold-start-review"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    mode_arg = str(getattr(args, "mode", None) or "").strip().lower()
    # `--show` is a display request only when no operand is present: with a
    # value it must apply it like `set-venue --show <id>` does, never
    # silently discard the operand and exit 0.
    show = not mode_arg
    if show:
        print(f"[set-cold-start-review] cold-start review: {cold_start_review_of(ctx)} "
              f"(a root without the key plans none; `on` adds one independent discovery session "
              f"beside each full-scope round's review, with every declared verifier re-run by "
              f"the orchestrator)")
        return
    if mode_arg not in COLD_START_REVIEW_MODES:
        die(f"set-cold-start-review needs one of {', '.join(COLD_START_REVIEW_MODES)} (got {mode_arg!r})",
            code=2)
    if mode_arg == "on" and journal_is_scoped(ctx):
        # A concern-scoped revision may edit only the admitted concerns: a
        # general discovery probe would add X-9xx findings that are not
        # reviewer concerns. Setup already forces the policy off; the setter
        # must not reopen the hole.
        die("cold_start_review is fixed off in a concern-scoped revision mode "
            f"({journal_mode_of(ctx)}): the cold-start review is a general discovery pass and "
            "its findings are not reviewer concerns", code=2)
    if mode_arg == "off" and not guided_review_enabled(ctx) \
            and cold_start_review_of(ctx) != "off":
        # `--no-guided-review` leaves the cold-start review as the round's ONLY
        # finding source; turning it off here would leave the plan with none
        # (setup already refuses the same combination) (F05). A root that is
        # ALREADY both-reviews-off is idempotent, not a new loss of coverage
        # (F49).
        die("cold_start_review cannot be turned off on a --no-guided-review root: the "
            "cold-start review is the round's only finding source. Turn the guided review "
            "back on first, or start a fresh root with both policies as intended", code=2)
    begin_run_log("set-cold-start-review", ctx.root, sys.argv)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        die(f"this root already has {len(ctx.state['runs'])} run record(s): the cold-start "
            f"review policy "
            f"changes a future round's plan.\n"
            f"       Re-run `set-cold-start-review {mode_arg} --force` if the change is intended "
            f"(rounds whose review has not been materialized yet will use it).")
    with ctx.lock("set-cold-start-review"):
        ctx.cfg["cold_start_review"] = mode_arg
        _save_root_config(ctx, "set-cold-start-review", detail=mode_arg)
    detail = ("one cold-context independent discovery session per full-scope round, findings "
              "X-9xx, every declared verifier re-run at postcheck time" if mode_arg == "on"
              else "no cold-start session is planned")
    print(f"[set-cold-start-review] cold-start review: {mode_arg} ({detail})")


def cmd_set_author_to_complete(args) -> None:
    """Set (or show) where the stages put "[AUTHOR_TO_COMPLETE ...]" hand-off items.

    "readme" (the default) forbids the literal token in every document and records
    each missing item in ONE `README-AUTHOR-TO-COMPLETE.md` in the package root,
    beside the cover letter and main text. The README is the author's checklist
    and is never submitted (README*.md is dropped, rule 9).

    "document" (`--author-to-complete document`) keeps the
    in-document marker convention: a missing item is scaffolded with the literal
    marker and listed for the author.

    "off" (`--author-to-complete off`) forbids the token in every file the
    stages write: the item is left out of the document -- a whole missing file is
    not scaffolded as a document of instructions -- and recorded in the package's
    own MANUAL_STEPS.md / CHANGELOG.md instead. Outside "document", a marker that
    is still present in a delivered package is a DEFECT of that package.

    Flipping the policy never changes a pin, a score or a champion, and it never
    changes what is TRUE about the package: the underlying gap counts exactly as
    it did (AGENTS.md rule 5). It changes two things only -- what the stage
    prompts instruct, and whether a shipped marker is a defect.
    """
    ctx = Ctx(_venue_command_root(args, "set-author-to-complete"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    mode_arg = str(getattr(args, "mode", None) or "").strip().lower()
    # `--show` is a display request only when no operand is present: with a
    # value it must apply it like `set-venue --show <id>` does, never
    # silently discard the operand and exit 0.
    show = not mode_arg
    if show:
        mode = author_to_complete_mode_of(ctx)
        how = {
            "document": ("a missing mandatory item is scaffolded with the literal "
                         f"{PLACEHOLDER_TOKEN}: ...] marker and listed for the author"),
            "readme": ("no document carries the marker: each missing item is recorded in "
                       f"{AUTHOR_TO_COMPLETE_README} in the package root (never submitted)"),
            "off": ("no file carries the marker: the item is left out of the document and "
                    "recorded in MANUAL_STEPS.md"),
        }[mode]
        print(f"[set-author-to-complete] hand-off items: {mode} ({how})")
        return
    # Reject anything outside the current mode names BEFORE normalising:
    # `_atc_mode` maps an unknown value to the default, which would silently turn
    # a typo into `readme` and report success for a policy the operator did not
    # ask for.
    if mode_arg not in AUTHOR_TO_COMPLETE_MODES:
        die(f"set-author-to-complete needs one of "
            f"{', '.join(AUTHOR_TO_COMPLETE_MODES)}; got {mode_arg!r}", code=2)
    mode_arg = _atc_mode(mode_arg)
    begin_run_log("set-author-to-complete", ctx.root, sys.argv)
    with ctx.lock("set-author-to-complete"):
        ctx.cfg["author_to_complete"] = mode_arg
        _save_root_config(ctx, "set-author-to-complete", detail=mode_arg)
    detail = {
        "document": ("the stages mark a missing mandatory item with the literal "
                     "\"[AUTHOR_TO_COMPLETE: ...]\" token and list it for the author (the "
                     "marker is a hand-off, never a defect)"),
        "readme": ("no document carries the marker; each missing item goes to "
                   f"{AUTHOR_TO_COMPLETE_README} beside the cover letter and main text "
                   "(never submitted), and a marker still present in a delivered package is "
                   "a defect"),
        "off": ("no file carries the marker; the item is left out of the document and "
                "recorded in MANUAL_STEPS.md, and a marker still present in a delivered "
                "package is a defect"),
    }[mode_arg]
    print(f"[set-author-to-complete] hand-off items: {mode_arg} ({detail}; the next plain "
          f"`run` writes its prompts under the new policy)")


def cmd_set_placeholder_file(args) -> None:
    """Add, clear or show the root's PLACEHOLDER-FILE declarations.

    A placeholder is a corpus file that stands in for data it does not contain
    -- the operator's example: "the haplotypes in Chisel ACT are actually the
    HG008 haplotypes (placeholders)". Placeholder files are IGNORED as evidence:
    the evidence pack lists them, no session may cite one as a producer, and a
    claim resting only on one is reported as unverified. Nothing is deleted; the
    declaration only says how to read the file.

    `set-placeholder-file 'raw-data/**/ACT*hap*'` adds a declaration (a
    package-relative path or a glob, matched against the path and the bare file
    name); `--clear` removes them all; no operand with `--show` prints the
    current list and how many files each pattern resolves to.
    """
    ctx = Ctx(_venue_command_root(args, "set-placeholder-file"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    patterns = [str(x).strip() for x in (getattr(args, "patterns", None) or [])
                if str(x).strip()]
    # One scalar is ONE pattern: iterating `"raw-data/*"` produced the single
    # characters r, a, w, ... and `*` then declared every file a placeholder,
    # changing which files count as evidence (F16). `_placeholder_globs_from_ctx`
    # is the same normalizer the evidence pack already uses.
    current = _placeholder_globs_from_ctx(ctx)
    if getattr(args, "show", False) and patterns:
        die("--show takes no pattern operand: it prints the current declarations. Run "
            "without --show to add one.", code=2)
    _mutating = bool(getattr(args, "clear", False)) or bool(patterns)
    if _mutating and ctx.state.get("runs") and not getattr(args, "force", False):
        # Declarations change which corpus files are EVIDENCE for every later
        # re-derivation (decide, a resumed run, readiness/evidence scans). Every
        # other plan-shaping setter guards a root with run records; this one
        # silently reinterpreted already-decided rounds.
        die(f"this root already has {len(ctx.state['runs'])} run record(s): the placeholder "
            f"declarations change which files count as evidence for every later "
            f"re-derivation.\n"
            f"       Re-run with --force if the change is intended.")
    if bool(getattr(args, "clear", False)):
        if patterns:
            die("--clear takes no pattern operand: it removes every declaration. Run without "
                "--clear to add one, or clear first and add in a second invocation.", code=2)
        begin_run_log("set-placeholder-file", ctx.root, sys.argv)
        with ctx.lock("set-placeholder-file"):
            ctx.cfg["placeholder_files"] = []
            _save_root_config(ctx, "set-placeholder-file", detail="cleared")
        print("[set-placeholder-file] cleared (no file is treated as a placeholder)")
        return
    # The declarations name PACKAGE-relative paths; on an existing root the
    # package that carries them is the pristine copy (`ctx.pristine`, which
    # resolves a pre-rename root's `non_revised/`), so the report resolves them
    # there rather than against the bookkeeping root. A fallback to `ctx.root`
    # made a declared pattern match nothing on an old root (F12).
    pkg_root = Path(ctx.pristine) if Path(ctx.pristine).is_dir() else ctx.root
    if not patterns:
        report = placeholder_files_report(
            pkg_root, extra_globs=current,
            area_names=submission_not_carried_areas(ctx))
        print(f"[set-placeholder-file] declared pattern(s): "
              f"{', '.join(current) if current else '(none)'}")
        if report.get("declared"):
            print("[set-placeholder-file] files treated as placeholders (ignored as evidence):")
            for rel in report["declared"]:
                print(f"  - {rel}: {report['reasons'].get(rel, 'declared')}")
        if report.get("detected_copies"):
            print("[set-placeholder-file] detected placeholder copies (identical bytes under "
                  "another sample/dataset name):")
            for row in report["detected_copies"][:20]:
                print(f"  - {row['file']} duplicates {row['duplicates']}")
        return
    merged = []
    for pat in current + patterns:
        if pat not in merged:
            merged.append(pat)
    begin_run_log("set-placeholder-file", ctx.root, sys.argv)
    with ctx.lock("set-placeholder-file"):
        ctx.cfg["placeholder_files"] = merged
        _save_root_config(ctx, "set-placeholder-file", detail=", ".join(merged))
    report = placeholder_files_report(pkg_root, extra_globs=merged,
                                      area_names=submission_not_carried_areas(ctx))
    print(f"[set-placeholder-file] declared {len(merged)} pattern(s); "
          f"{len(report.get('declared') or [])} file(s) resolve to a placeholder and are "
          f"ignored as evidence: "
          + (", ".join(report.get("declared") or []) or "(none yet -- the pattern matches no "
             "carried file; the next `run` re-checks it)"))


def cmd_set_champion_select(args) -> None:
    """Set (or show) how a future round's champion is chosen.

    This is the persisted counterpart of `setup/run --champion-select`: an
    existing root can switch to the no-judge `revise`/`integrate` modes without
    re-running setup. A decided round keeps the mode it recorded; the change
    plans the rounds that have not run yet.
    """
    ctx = Ctx(_venue_command_root(args, "set-champion-select"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    mode_arg = str(getattr(args, "mode", None) or "").strip().lower()
    # `--show` is a display request only when no operand is present: with a
    # value it must apply it like `set-venue --show <id>` does, never
    # silently discard the operand and exit 0.
    show = not mode_arg
    if show:
        print(f"[set-champion-select] mode: {champion_select_of(ctx)} "
              f"(judge = the relative-judgment panel; revise = promote a2; integrate = "
              f"promote i<M+2>; the no-judge modes are PROVISIONAL and need N=1)")
        return
    if mode_arg not in CHAMPION_SELECT_MODES:
        die(f"set-champion-select needs one of {', '.join(CHAMPION_SELECT_MODES)} "
            f"(got {mode_arg!r})", code=2)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        die(f"this root already has {len(ctx.state['runs'])} run record(s): the champion-"
            f"selection mode changes how future rounds are decided.\n"
            f"       Re-run `set-champion-select {mode_arg} --force` if the change is intended.")
    if mode_arg in ("revise", "integrate"):
        if journal_is_scoped(ctx) and mode_arg == "integrate":
            die(f"set-champion-select integrate has no meaning in revision mode "
                f"{journal_mode_of(ctx)!r}: a concern-scoped revision already promotes its "
                f"single revised candidate and runs no integration arm", code=2)
        _rounds = ctx.rounds_count()
        _rewrites = config_rewrite_totals(ctx.cfg, _rounds)
        _revises = counts_of(ctx.cfg, "revises", _rounds)
        _masks = masks_of(ctx.cfg, "integrators", _rounds)
        _enabled = []
        for _i, (_m, _n, _mask) in enumerate(zip(_rewrites, _revises, _masks), 1):
            if _n != 1:
                die(f"set-champion-select {mode_arg} needs exactly ONE revise arm in every "
                    f"round, but round {_i} plans N={_n}; fix `revises` first", code=2)
            if mode_arg == "integrate":
                _arm = _m + 2
                if not ((_mask >> (_arm - 1)) & 1):
                    _mask |= 1 << (_arm - 1)
                    _masks[_i - 1] = _mask
                    _enabled.append((_i, integrate_vid(_arm), _mask))
        if _enabled:
            ctx.cfg["integrators"] = _masks
            print("[set-champion-select] integrate enables the promoted integration arm: "
                  + ", ".join(f"round {i} -> {vid} (mask 0x{mask:X})"
                              for i, vid, mask in _enabled))
    begin_run_log("set-champion-select", ctx.root, sys.argv)
    with ctx.lock("set-champion-select"):
        ctx.cfg["champion_select"] = mode_arg
        _save_root_config(ctx, "set-champion-select", detail=mode_arg)
    print(f"[set-champion-select] mode: {mode_arg}"
          + ("" if mode_arg == "judge" else " (PROVISIONAL: no judge panel)"))


def _adopt_sweep_source(arg: str) -> Path:
    """The new_sweeps.md a `--proposals` argument names (a file or a sandbox)."""
    p = Path(str(arg)).expanduser()
    if p.is_dir():
        for rel in ("guided_review/round2/new_sweeps.md", "new_sweeps.md"):
            if (p / rel).is_file():
                return p / rel
        die(f"{p} carries no guided_review/round2/new_sweeps.md (nor a bare new_sweeps.md): pass the "
            f"proposal file or a review sandbox root", code=2)
    return p


def cmd_adopt_sweep(args) -> None:
    """`adopt-sweep`: validate a discovery proposal file; with --yes, append it.

    D5's proposals used to die in guided_review/round2/new_sweeps.md ("the orchestrator
    ARCHIVES that file for you but does not apply the proposals itself"), so in
    an unattended chain of runs a discovered class could be re-discovered
    forever. This command is the adoption step: it parses the proposal blocks,
    refuses anything that is not sweeps.md-shaped or does not continue the
    numbering, checks the target for collisions, and (with --yes) appends the
    validated blocks to the skill's `references/sweeps.md` while re-syncing the
    standalone review prompt's appendix to it (validate_skill.py's D10).
    """
    src = _adopt_sweep_source(getattr(args, "proposals", ""))
    if src.is_symlink() or not src.is_file():
        die(f"--proposals {src} is not a regular file", code=2)
    sweeps = (Path(str(args.sweeps)).expanduser() if getattr(args, "sweeps", None) else
              Path(__file__).resolve().parent / "paper-skills" / "paper-review"
              / "references" / "sweeps.md")
    _snap = frozen_snapshot_root()
    if _snap and is_within(sweeps, Path(_snap["root"])):
        # The default target is the paper-skills pack frozen BESIDE this running
        # driver. Rewriting it leaves the root's recorded module manifest stale,
        # so the very next `run`/`decide` refuses the root, and `sync-code`
        # would copy the maintained pack back over the adoption. The adoption
        # belongs in the maintained checkout, then `sync-code` into the root.
        die(f"adopt-sweep would rewrite the FROZEN paper-skills of the root it is "
            f"running from ({_snap['root']}), which would stop that root matching its "
            f"own recorded module manifest.\n"
            f"       Run adopt-sweep from the MAINTAINED checkout (the tree holding the "
            f"paper_refine_pipeline.py you maintain), then sync the root:\n"
            f"       python3 {_snap.get('origin_path') or '<maintained>/paper_refine_pipeline.py'} "
            f"sync-code --root {shlex.quote(str(_snap['root']))}", code=2)
    if not sweeps.is_file():
        die(f"the target sweeps.md {sweeps} does not exist (pass --sweeps PATH)", code=2)
    try:
        text = read_text_bounded(src)
        cur = read_text_bounded(sweeps)
    except OSError as e:                                          # noqa: BLE001
        die(f"could not read {src} / {sweeps}: {e}", code=2)
    if text is None or cur is None:
        die(f"could not read {src} / {sweeps}: a symlink/non-regular file or over the "
            f"byte budget", code=2)
    proposals, problems = parse_sweep_proposals(text)
    if not proposals:
        if DISCOVERY_NO_PROPOSAL_RE.search(text):
            print(f"[adopt-sweep] {src}: no new-sweep proposals (the file says so); nothing "
                  f"to adopt")
            return
        print(f"[adopt-sweep] {src} carries no `## M<NN> -- <name>` proposal block")
        raise SystemExit(1)
    problems += adopt_sweep_problems(proposals, cur)
    print(f"[adopt-sweep] {src}: {len(proposals)} proposal(s) -> {sweeps}")
    for sid, name, _block in proposals:
        print(f"  - {sid}: {name}")
    if problems:
        print(f"[adopt-sweep] REFUSED: {len(problems)} problem(s):")
        for p in problems:
            print(f"  - {p}")
        raise SystemExit(1)
    if not getattr(args, "yes", False):
        print("[adopt-sweep] dry run: nothing was written. Re-run with --yes to append the "
              "proposal(s) to sweeps.md and re-sync the standalone prompt's appendix.")
        return

    def _adopted(block: str) -> str:
        lines = block.rstrip("\n").split("\n")
        lines[0] = re.sub(r"\s*[\(\[]proposed[\)\]]\s*$", "", lines[0]).rstrip()
        return "\n".join(lines)

    new_text = (cur.rstrip("\n") + "\n\n"
                + "\n\n".join(_adopted(b) for _sid, _name, b in proposals) + "\n")
    write_text_atomic(sweeps, new_text)
    note = resync_sweeps_appendix(sweeps, new_text)
    print(f"[adopt-sweep] appended {len(proposals)} proposal(s) to {sweeps}")
    print(f"[adopt-sweep] {note}")
    print("[adopt-sweep] follow-ups: the review now runs the new sweep id(s), so their coverage "
          "rows, artifacts and finding rules must be implemented in the review skill + prompts "
          "(and a regression test added) before the next round; `selfcheck`/`validate_skill.py` "
          "will report any inconsistency.")


def _freeze_journal_feedback(root: Path, src: Path) -> str:
    """Freeze one journal-feedback file INSIDE `root`; return a root-relative path.

    AGENTS.md rule 11: a root may read only files it carries. An operator-named
    letter outside `--source` used to be stored as an absolute path in
    pipeline_config.json, so editing/moving/deleting it later silently changed
    what the root consumed. A file already under the root keeps its path; an
    external one is copied to `<root>/frozen_feedback/` under a content-stable
    name and the stored path points there.
    """
    root = root.resolve()
    src = Path(src).resolve()
    if is_within(src, root):
        return src.relative_to(root).as_posix()
    dest_dir = root / "frozen_feedback"
    dest_dir.mkdir(parents=True, exist_ok=True)
    tag = hashlib.sha1(str(src).encode("utf-8")).hexdigest()[:8]
    dest = dest_dir / f"{src.stem}-{tag}{src.suffix}"
    # A deterministic destination name can be pre-created as a symlink; both
    # `is_file()` and `copy2` followed it, so the operator's letter was written
    # through the link and the "frozen" input stayed a live link (F35). Replace
    # the entry itself, atomically, through a reserved descriptor.
    if dest.is_symlink() or not dest.is_file() \
            or sha256_file(dest) != sha256_file(src):
        def _copy_feedback(f, _src=src):
            with open(_src, "rb") as src_file:
                shutil.copyfileobj(src_file, f)

        _atomic_write_bytes(tmp_path_for(dest), dest, _copy_feedback, binary=True)
    return dest.relative_to(root).as_posix()


def _restored_round_indices(value) -> list:
    """Validate the saved `scoped_mode_restore.round_indices` and normalize it.

    A JSON STRING such as "12" is iterable, so the old comprehension turned it
    into [1, 2] -- one index per character -- instead of reporting the damaged
    key (F24). Only a list/tuple (or a single integer) is accepted.
    """
    if isinstance(value, bool) or not isinstance(value, (int, list, tuple)):
        die("pipeline_config.json: scoped_mode_restore.round_indices is "
            "damaged (expected a list of integers); repair that key and "
            "retry", code=2)
    items = [value] if isinstance(value, int) else list(value)
    try:
        ints = [int(x) for x in items]
    except (TypeError, ValueError, OverflowError):
        # A hand-edited pipeline_config.json can carry a >4300-digit string,
        # which int() refuses; report the damaged key instead of aborting the
        # set-* command (F40).
        die("pipeline_config.json: scoped_mode_restore.round_indices is "
            "damaged (expected a list of integers); repair that key and "
            "retry", code=2)
    return normalize_round_indices(ints)


def cmd_set_revision_mode(args) -> None:
    """Set (or show) the journal revision mode of an existing root.

    `continue` restores the historical pipeline. Switching to major/minor
    normalises the round plan to what that mode permits (rewrites 0, one
    revision arm, no integration, one round) and says so. Switching to
    transfer/resubmit only records the mode: the standard rounds still apply,
    with the journal feedback added as an input. `init` records the mode and
    runs the conform (template-first) stage before round 1 -- no feedback.
    `llm` records the LLM-review mode. A corpus that merely carries a non-empty
    `llm-review-feedback/` does not select it.
    """
    ctx = Ctx(_venue_command_root(args, "set-revision-mode"),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load()
    mode_arg = str(getattr(args, "mode", None) or "").strip().lower()
    # `--show` is a display request only when no operand is present: with a
    # value it must apply it like `set-venue --show <id>` does, never
    # silently discard the operand and exit 0.
    show = not mode_arg
    if show:
        mode = journal_mode_of(ctx)
        info = JOURNAL_MODES[mode]
        feedback = [str(p) for p in ((ctx.cfg or {}).get("journal_feedback") or [])]
        print(f"[set-revision-mode] mode: {mode} (option {info['option']}) -- {info['label']}")
        print(f"[set-revision-mode] response to reviewers: "
              f"{'required' if info['response'] else 'not written'}; "
              f"rewrites: {'allowed' if info['rewrites'] else 'forbidden'}; "
              f"edits: {'concern-scoped only' if info['scoped'] else 'the full review findings'}")
        if info.get("feedback"):
            if mode == JOURNAL_MODE_LLM:
                print("[set-revision-mode] feedback source: llm-review-feedback/ only "
                      "(false positives pre-filtered); no journal decision letter is read")
            else:
                print(f"[set-revision-mode] feedback from: "
                      f"{(ctx.cfg or {}).get('journal_feedback_from') or '(not set)'}; "
                      f"named feedback file(s): "
                      f"{', '.join(feedback) if feedback else '(not set)'}")
            llm_hits = [label for _p, label in journal_llm_feedback_files(ctx)]
            print(f"[set-revision-mode] LLM review file(s): "
                  f"{', '.join(llm_hits) if llm_hits else '(none found)'}")
        elif mode != JOURNAL_MODE_CONTINUE:
            print("[set-revision-mode] this mode reads no journal feedback and writes no "
                  "response letter")
        return
    mode_arg = normalize_revision_mode(mode_arg)
    if mode_arg not in JOURNAL_MODES:
        die(f"set-revision-mode needs one of {', '.join(JOURNAL_MODES)} (got {mode_arg!r}): "
            f"continue (the historical workflow, the pipeline's own guided-review/revise rounds) / "
            f"init (conform into the venue template first, "
            f"then the pipeline's own rounds) / transfer (option 1) / resubmit (option 2) / "
            f"major (option 3) / minor (option 4) / llm (option 5: the pre-filtered "
            f"{LLM_FEEDBACK_DIR}/ review only)", code=2)
    begin_run_log("set-revision-mode", ctx.root, sys.argv)
    if ctx.state.get("runs") and not getattr(args, "force", False):
        die(f"this root already has {len(ctx.state['runs'])} run record(s): the revision mode "
            f"decides which stages those runs were built for.\n"
            f"       Re-run `set-revision-mode {mode_arg} --force` if the change is intended.")
    named = [str(x) for x in (getattr(args, "journal_feedback", None) or []) if str(x).strip()]
    info = JOURNAL_MODES[mode_arg]
    # The same refusal `setup` applies: a feedback-consuming mode replaces the
    # guided review with the concerns ledger, and the guided review is the
    # session that reconciles every concern. The setter used to have no such
    # check, so a root created with `--no-guided-review` could be switched to
    # transfer/resubmit/llm and leave the letter unanswered (F84).
    if info["feedback"]:
        if str((ctx.cfg or {}).get("guided_review")
               or GUIDED_REVIEW_DEFAULT).lower() == "off":
            die(f"revision mode {mode_arg!r} reads an editors'/reviewers' letter, but this "
                f"root was created with --no-guided-review: the guided review is the "
                f"session that reconciles every concern, so switching would leave the "
                f"letter unanswered. Re-create the root with the guided review ON, or "
                f"choose a mode that reads no feedback.", code=2)
    if info["feedback"] and mode_arg != JOURNAL_MODE_LLM:
        # Resolve/validate ONLY for a mode that reads a journal letter. A
        # no-feedback mode (init/continue) documents the flag as ignored, and
        # llm reads only llm-review-feedback/ (setup skips the same validation),
        # so a stale path must not be fatal there (F215).
        _named_resolved = []
        for item in named:
            q = Path(item).expanduser()
            if not q.is_absolute():
                # Deterministic root-relative resolution, matching the help
                # text; never fall back to cwd (F138).
                q = ctx.root / q
            if not q.is_file():
                die(f"--journal-feedback {item!r} does not exist (looked for {q}).")
            if mode_arg != JOURNAL_MODE_LLM:
                # Freeze an external letter into the root and store it
                # root-relative; the root must not read a mutable path outside
                # itself (rule 11).
                _named_resolved.append(_freeze_journal_feedback(ctx.root, q))
            else:
                _named_resolved.append(str(q))
        named = _named_resolved
    if named and not info["feedback"]:
        print(f"[set-revision-mode] note: mode {mode_arg!r} reads no journal feedback; "
              f"--journal-feedback/--journal-feedback-from are ignored")
    if mode_arg == JOURNAL_MODE_LLM and (named or getattr(args, "journal_feedback_from", None)):
        print(f"[set-revision-mode] note: mode {JOURNAL_MODE_LLM!r} reads ONLY "
              f"{LLM_FEEDBACK_DIR}/; --journal-feedback/--journal-feedback-from are ignored")
    with ctx.lock("set-revision-mode"):
        _prev_mode = journal_mode_of(ctx)
        ctx.cfg["revision_mode"] = mode_arg
        # The feedback keys belong ONLY to the modes that read a human letter
        # (setup writes them under the same test). A mode that does not read
        # one must clear the keys a previous mode recorded, or the config
        # contradicts the mode and a later switch back silently reuses a stale
        # letter path the operator did not name (F238).
        _reads_human_letter = bool(info["feedback"]) and mode_arg != JOURNAL_MODE_LLM
        if _reads_human_letter:
            if named:
                ctx.cfg["journal_feedback"] = named
            if getattr(args, "journal_feedback_from", None):
                ctx.cfg["journal_feedback_from"] = _validate_feedback_from(
                    args.journal_feedback_from)
        else:
            ctx.cfg.pop("journal_feedback", None)
            ctx.cfg.pop("journal_feedback_from", None)
        forced = []
        if info["scoped"]:
            if _prev_mode not in (JOURNAL_MODE_MAJOR, JOURNAL_MODE_MINOR):
                # Remember the operator's own policies before the scoped mode
                # overrides them. A root that entered via `setup` already
                # carries this record.
                _plan_small, _plan_large = config_rewrite_splits(
                    ctx.cfg, config_rounds(cfg=ctx.cfg))
                ctx.cfg.setdefault("scoped_mode_restore", {
                    "audit": str(ctx.cfg.get("audit", DEFAULT_AUDIT) or DEFAULT_AUDIT),
                    # The chain reader uses this key, and an explicit `off` is
                    # the operator's opt-out. Omitting it from the snapshot made
                    # the restore branch re-enable the chain with its default
                    # fallback, silently overriding that decision (F23).
                    "revision_audit_chain": str(
                        ctx.cfg.get("revision_audit_chain",
                                    "on-with-both-judged")
                        or "on-with-both-judged").lower(),
                    # Record the RAW policy (None when the root predates the key):
                    # a legacy root must get the key back as ABSENT, not as the
                    # current default `on` (F23).
                    "cold_start_review": (str(ctx.cfg.get("cold_start_review")).lower()
                                          if "cold_start_review" in ctx.cfg else None),
                    "review_split": str(ctx.cfg.get("review_split", "off") or "off"),
                    # `config_rounds` is the one reader that catches Infinity
                    # (1e400) as well as a non-numeric value (F12).
                    "rounds": config_rounds(cfg=ctx.cfg),
                    # A hand-edited root carries the scalar spelling the plan
                    # readers accept (judges=2); `list(2)` crashed the mode
                    # change (F088). Normalize through the same helpers.
                    "judges": counts_of(ctx.cfg, "judges", config_rounds(cfg=ctx.cfg)),
                    "post_repair_judges": (
                        list(ctx.cfg.get("post_repair_judges"))
                        if isinstance(ctx.cfg.get("post_repair_judges"), (list, tuple))
                        else (None if ctx.cfg.get("post_repair_judges") is None
                              else [ctx.cfg.get("post_repair_judges")])),
                    "rewrites": config_rewrite_totals(ctx.cfg,
                                                      config_rounds(cfg=ctx.cfg)),
                    "small_rewrites": _plan_small,
                    "large_rewrites": _plan_large,
                    "revises": counts_of(ctx.cfg, "revises", config_rounds(cfg=ctx.cfg)),
                    "integrators": masks_of(ctx.cfg, "integrators",
                                            config_rounds(cfg=ctx.cfg)),
                    "round_indices": (list(ctx.cfg.get("round_indices"))
                                      if ctx.cfg.get("round_indices") else None),
                    # The scoped mode also forces champion_select=revise and may
                    # run with a scoped review_scope; leaving the mode must put
                    # the operator's own values back (F09).
                    "champion_select": str(ctx.cfg.get("champion_select")
                                           or DEFAULT_CHAMPION_SELECT),
                    "review_scope": list(ctx.cfg.get("review_scope")
                                         or DEFAULTS["review_scope"]),
                })
            rounds = config_rounds(cfg=ctx.cfg)
            if rounds != 1:
                ctx.cfg["rounds"] = 1
                forced.append("rounds=1")
            _judges = counts_of(ctx.cfg, "judges", 1)
            _configured = ctx.cfg.get("judges")
            _configured = (list(_configured) if isinstance(_configured, (list, tuple))
                           else ([] if _configured is None else [_configured]))
            if _configured != _judges:
                # `counts_of(..., 1)` is ALWAYS one entry, so the old
                # `len(_judges) != 1` test never fired and a three-round
                # `judges: [2,1,1]` survived a one-round scoped mode (F088).
                # Compare the CONFIGURED list with the normalized one-round
                # plan, and keep the pre-truncation plan in the restore record.
                ctx.cfg["judges"] = _judges
                forced.append(f"judges={_judges} (one round)")
            _post = ctx.cfg.get("post_repair_judges")
            if _post is not None:
                _post_list = (_post if isinstance(_post, (list, tuple)) else [_post])
                if len(_post_list) != 1:
                    ctx.cfg["post_repair_judges"] = list(_post_list[:1])
                    forced.append("post_repair_judges (one round)")
            _scope = list(ctx.cfg.get("review_scope") or DEFAULTS["review_scope"])
            if len(_scope) != 1:
                ctx.cfg["review_scope"] = _scope[:1]
                forced.append(f"review_scope={_scope[:1]} (one round)")
            _scoped_small, _scoped_large = config_rewrite_splits(ctx.cfg, 1)
            if (counts_of(ctx.cfg, "rewrites", 1) != [0]
                    or _scoped_small != [0] or _scoped_large != [0]):
                ctx.cfg["rewrites"] = [0]
                ctx.cfg["small_rewrites"] = [0]
                ctx.cfg["large_rewrites"] = [0]
                forced.append("rewrites=0")
            if counts_of(ctx.cfg, "revises", 1) != [1]:
                ctx.cfg["revises"] = [1]
                forced.append("revises=1")
            if masks_of(ctx.cfg, "integrators", 1) != [0]:
                ctx.cfg["integrators"] = [0]
                forced.append("integrators=0")
            if ctx.cfg.pop("round_indices", None) is not None:
                forced.append("round_indices cleared (a scoped revision has one round)")
            if str(ctx.cfg.get("champion_select") or DEFAULT_CHAMPION_SELECT) == "integrate":
                ctx.cfg["champion_select"] = "revise"
                forced.append("champion_select=revise (a scoped revision has no integration arm)")
            ctx.cfg["audit"] = "off"
            ctx.cfg["review_finding_filtering"] = "off"
            forced.append("review_finding_filtering=off")
            # Keep the operator's revision-audit policy: the scoped variant
            # audits the revision's own delta against the repaired concerns.

            # Write the key `revision_chain_enabled()` actually reads. The
            # legacy `revision_audit` key alone was ignored, so the mandatory
            # audit stayed off for a scoped mode entered this way. An explicit
            # setup opt-out (`revision_audit_chain: off`) stays recorded.
            _chain_key = str(ctx.cfg.get("revision_audit_chain",
                                         "on-with-both-judged")
                             or "on-with-both-judged").strip().lower()
            _mode_chain = ("off" if _chain_key == "off"
                           else ("on-with-both-judged"
                                 if _chain_key == "on-with-both-judged" else "on"))
            ctx.cfg["revision_audit_chain"] = _mode_chain
            forced.append(f"revision_audit_chain={_mode_chain} (mandatory concern-scoped "
                          f"post-write audit)")
            if str(ctx.cfg.get("cold_start_review", COLD_START_REVIEW_DEFAULT)).lower() != "off":
                ctx.cfg["cold_start_review"] = "off"
                forced.append("cold_start_review=off (scoped edits are driven by the concerns)")
            if str(ctx.cfg.get("review_split", "off") or "off").strip().lower() != "off":
                ctx.cfg["review_split"] = "off"
                forced.append("review_split=off (a scoped revision runs the concerns review, "
                              "not the split guided review)")
        elif _prev_mode in (JOURNAL_MODE_MAJOR, JOURNAL_MODE_MINOR):
            # Leaving a scoped mode restores the historical plan the mode
            # replaced. Without this the root kept `rounds=1`, `rewrites=[0]`,
            # `integrators=[0]`, `review_scope=[formatting-writing]` and
            # `audit=off` while `journal_is_scoped` was already false -- neither
            # the documented default three-round workflow nor a scoped revision.
            saved = ctx.cfg.pop("scoped_mode_restore", None) or {}
            for _key in ("rounds", "judges", "post_repair_judges", "rewrites", "revises", "review_scope",
                         "integrators"):
                _value = saved.get(_key, DEFAULTS.get(_key))
                if _key == "post_repair_judges" and _value is None:
                    _value = ctx.cfg.get("judges")
                if _value is None:
                    continue
                ctx.cfg[_key] = list(_value) if isinstance(_value, list) else _value
                forced.append(f"{_key}={ctx.cfg[_key]} (restored)")
            if "small_rewrites" in saved or "large_rewrites" in saved:
                _small = list(saved.get("small_rewrites") or DEFAULTS["small_rewrites"])
                _large = list(saved.get("large_rewrites") or DEFAULTS["large_rewrites"])
                ctx.cfg["small_rewrites"] = _small
                ctx.cfg["large_rewrites"] = _large
                ctx.cfg["rewrites"] = [int(s) + int(l) for s, l in zip(_small, _large)]
                forced.append(f"small_rewrites={_small} (restored)")
                forced.append(f"large_rewrites={_large} (restored)")
            else:
                _totals = counts_of(ctx.cfg, "rewrites", config_rounds(cfg=ctx.cfg))
                _small = [int(m) // 2 for m in _totals]
                _large = [int(m) - int(m) // 2 for m in _totals]
                ctx.cfg["small_rewrites"] = _small
                ctx.cfg["large_rewrites"] = _large
                forced.append("small_rewrites/large_rewrites derived from the restored legacy "
                              "rewrite counts")
            if saved.get("round_indices"):
                ctx.cfg["round_indices"] = _restored_round_indices(saved["round_indices"])
                forced.append(f"round_indices={ctx.cfg['round_indices']} (restored)")
            else:
                ctx.cfg.pop("round_indices", None)
            if saved.get("champion_select"):
                ctx.cfg["champion_select"] = str(saved["champion_select"])
                forced.append(f"champion_select={ctx.cfg['champion_select']} (restored)")
            if isinstance(saved.get("review_scope"), list) and saved["review_scope"]:
                ctx.cfg["review_scope"] = [str(x) for x in saved["review_scope"]]
                forced.append(f"review_scope={ctx.cfg['review_scope']} (restored)")
            ctx.cfg["audit"] = str(saved.get("audit")
                                   or DEFAULT_REVIEW_FINDING_FILTERING)
            ctx.cfg["review_finding_filtering"] = ctx.cfg["audit"]
            forced.append(f"audit={ctx.cfg['audit']} (restored)")
            # Restore ONLY the key the chain reader uses. The legacy
            # `revision_audit` spelling is documented as ignored; falling back
            # to it let a pre-key restore record resurrect an opt-out and
            # disable the mandatory chain.
            ctx.cfg["revision_audit_chain"] = str(
                saved.get("revision_audit_chain") or "on-with-both-judged").lower()
            forced.append(f"revision_audit_chain={ctx.cfg['revision_audit_chain']} "
                          f"(restored)")
            _saved_cold = saved.get("cold_start_review", COLD_START_REVIEW_DEFAULT)
            if _saved_cold is None:
                ctx.cfg.pop("cold_start_review", None)
                forced.append("cold_start_review unset (this root had no policy key)")
            else:
                ctx.cfg["cold_start_review"] = str(_saved_cold).lower()
                forced.append(f"cold_start_review={ctx.cfg['cold_start_review']} (restored)")
            if "review_split" in saved:
                _saved_split = str(saved.get("review_split") or "off").strip().lower()
                if _saved_split in REVIEW_SPLIT_MODES:
                    ctx.cfg["review_split"] = _saved_split
                    forced.append(f"review_split={_saved_split} (restored)")
        _save_root_config(ctx, "set-revision-mode", detail=mode_arg)
    print(f"[set-revision-mode] mode: {mode_arg} (option {info['option']}) -- {info['label']}")
    for f in forced:
        print(f"[set-revision-mode]   forced by the mode: {f}")
    if info.get("feedback"):
        hits = journal_feedback_files(ctx)
        llm_hits = journal_llm_feedback_files(ctx)
        print(f"[set-revision-mode] feedback file(s): "
              + (", ".join(label for _p, label in hits) if hits
                 else "(no human letter found)"))
        print(f"[set-revision-mode] LLM review file(s): "
              + (", ".join(label for _p, label in llm_hits) if llm_hits else "(none)"))
        if not hits and not llm_hits:
            print("[set-revision-mode]   `run` will refuse until the feedback is in the corpus "
                  "(human-review-feedback/ or llm-review-feedback/) or named with "
                  "--journal-feedback")


def only_names_explicit_stage(spec, stage: str) -> bool:
    """Did the selection NAME `stage` explicitly (class, ROUND:stage, or session)?

    `all`/an empty selection names nothing explicitly; a round in full
    (`--only 1`) does not name a stage either.
    """
    if spec is None or getattr(spec, "all_stages", False):
        return False
    stages = set(getattr(spec, "stages", ()) or ())
    for _v in (getattr(spec, "pairs", {}) or {}).values():
        stages |= set(_v or ())
    if stage in stages:
        return True
    for _tokens in (getattr(spec, "sessions", {}) or {}).values():
        if any(spec._token_stage(tok) == stage for tok in (_tokens or ())):
            return True
    return False


def only_is_template_stage_only(spec) -> bool:
    """`--only conform` / `--only 1:conform`: that stage alone."""
    if spec is None or getattr(spec, "all_stages", False):
        return False
    stages = set(getattr(spec, "stages", ()) or ())
    pairs = getattr(spec, "pairs", {}) or {}
    stages |= {s for v in pairs.values() for s in (v or ())}
    stages = set(stages)
    sessions = getattr(spec, "sessions", {}) or {}
    # A judge selector (`conform,wstruct1_j1`, `conform,r1_judge_wsent1_j1`) is a
    # session too: the items are a UNION, so such a selection must run the
    # template stage AND the named judge session, never short-circuit to the
    # template-stage-only exit just because `sessions` is empty.
    judge_selectors = getattr(spec, "judge_selectors", {}) or {}
    judge_run_ids = getattr(spec, "judge_run_ids", None) or []
    return (stages == {"conform"} and not any(sessions.values())
            and not any(judge_selectors.values()) and not judge_run_ids)


def validate_only_selectors(ctx: Ctx, only, flag: str = "--only") -> None:
    """Refuse an `--only` SESSION item this plan cannot satisfy.

    Two namespaces, each validated against the plan before anything starts:

      * a producing session (`r1_wsent1`, `wstruct1`, `integrator2`) must be a
        session the round's plan runs -- the rewrites/revises the round's counts
        give, the integration arms its mask selected, and its review (with B) and
        audit sessions;
      * a judge session (`r1_judge_<version>_j<k>`, `wsent1_j1`, `judge1`) against the
        JUDGEABLE ids (the original, the pool and those arms) and the round's
        `--judges` count -- see parse_judges_enabled.

    A roundless item applies to every round that HAS the session, so it only dies
    when no round of the plan has it. Either way the typo dies here, with the
    values that exist, instead of quietly running a different selection later.
    """
    if only is None:
        return
    R = ctx.rounds_count()
    plans = {r: round_run_plan(ctx, r) for r in range(1, R + 1)}
    planned = {r: [session_id_of_entry(e) for e in plans[r]]
               for r in range(1, R + 1)}
    planned_ids = {r: {str(e.get("id")) for e in plans[r]}
                   for r in range(1, R + 1)}
    # Champion audit/repair and post-repair judge sessions are real producing
    # sessions (`run --only champion_audit` launches them; `agents` lists them)
    # but they are not entries of round_run_plan, so accept their tokens when
    # the round's champion chain can actually run.
    _champ_tokens = ("champion_audit", "champion_repair", "post_repair_judge")
    for r in range(1, R + 1):
        if (round_champion_select(ctx, r) == "judge"
                and champion_audit_of(ctx) != "off"):
            planned[r] = list(planned[r]) + list(_champ_tokens)
    if only.sessions.get(None):
        missing = [tok for tok in only.sessions[None]
                   if not any(tok in planned[r] for r in planned)]
        if missing:
            die(f"{flag}: no round of this pipeline runs session(s) {', '.join(missing)}; "
                f"round 1 plans {', '.join(planned[1])} (the revise arms are numbered from a2, "
                f"so `reviser1` is a2)", code=2)
    for r in sorted(k for k in only.sessions if k is not None):
        for tok in only.sessions[r]:
            if tok not in planned[r]:
                die(f"{flag}: round {r} plans no session {tok!r}; it runs "
                    f"{', '.join(planned[r])} (the revise arms are numbered from a2, so "
                    f"`reviser1` is a2, `reviser2` a3, ...)", code=2)
    # The exact chain run ids `agents` prints name ONE plan entry. A typo or an
    # id from a root whose chain is off must die here, before anything starts,
    # like every other selector in this grammar.
    for r in sorted(k for k in only.run_ids if k is not None and k <= R):
        for rid in sorted(only.run_ids[r]):
            if rid not in planned_ids.get(r, set()):
                die(f"{flag}: round {r} plans no run {rid!r}; this root's run ids are "
                    f"{', '.join(sorted(planned_ids.get(r, set()))) or '(none)'} "
                    f"(the linear post-revise chain's ids are the ones `agents` prints)",
                    code=2)
    keys = {k for k in only.judge_selectors if k is not None}
    if only.judge_selectors.get(None):
        # a roundless selector applies to every round that has the version, so it
        # is validated in each of them (parse_judges_enabled skips the rest)
        keys |= set(range(1, R + 1))
    for r in sorted(k for k in keys if k <= R):
        spec = only.judge_spec_for(r)
        if not spec:
            continue
        try:
            parse_judges_enabled(spec, R, lambda rr: judgeable_ids(ctx, rr),
                                 lambda rr: round_judges(ctx, rr))
        except ValueError as e:
            die(f"{flag}: {e}", code=2)


def no_progress_measure(row: dict):
    """The per-row progress key for `--stop-after-no-progress`.

    This is the live `champion_sort_key()` minus the digest. Only the DIGEST
    term is dropped -- an identity choice is not evidence of progress. A missing
    ordered census stays MISSING EVIDENCE (the shared key's sentinel), never a
    total or a zero: substituting one made an unmeasured row the cleanest
    possible key and silently disabled the flag (F009).
    """
    if not row:
        return None
    return champion_sort_key(row)[:-1]


def _agent_pair_from_options(harness: str, model: str,
                             fallback_harness: str = None,
                             fallback_model: str = None) -> tuple:
    """Resolve the two independent options, filling one from the other/default.

    A missing side is NOT guessed across the wire-protocol boundary: the
    model's default harness (GPT -> gpt-codex, Claude -> claude-code,
    DeepSeek/Qwen/Dots -> dsh) or the harness's default model (dsh ->
    deepseek-flash, gpt-codex -> gpt-sol, claude-code -> claude-sonnet) wins.
    """
    if not harness and not model:
        return (fallback_harness or DEFAULT_AGENT_HARNESS,
                fallback_model or agent_model_for_harness(fallback_harness
                                                         or DEFAULT_AGENT_HARNESS))
    if harness and not model:
        return harness, agent_model_for_harness(harness)
    if model and not harness:
        return agent_harness_for_model(model), model
    return harness, model


def _apply_reasoning_effort(args) -> None:
    """Export --reasoning-effort for every generated provider route.

    The shared runtime reads PAPER_AGENT_REASONING_EFFORT when it writes a DSH
    patch, a Codex ``-c`` override or the Claude Code environment, so the
    option is applied once here; child adapters inherit it.  The legacy
    ``--agent dsh`` shortcut is refused: it boots the shipped profile, which
    owns its own ``reasoningEffort``, so the flag could not be honoured.
    """
    value = getattr(args, "reasoning_effort", None)
    if not value:
        return
    os.environ[_model_runtime.AGENT_REASONING_EFFORT_ENV] = str(value).strip().lower()


def cmd_run(args) -> bool:
    """`run` entry point: take the root lock, then drive the rounds.

    Returns True when every configured round is complete at the end, so a
    `run-decide` caller can skip the decide phase after a manual pause instead
    of writing a decision for an unfinished root.
    """
    _apply_reasoning_effort(args)
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    ctx.load(allow_legacy_pristine=True)
    refuse_foreign_pipeline(ctx, "run")
    install_document_roles(ctx)
    refuse_broken_document_roles(ctx, "run")
    # WHICH CODE THIS RUN WILL EXECUTE, before it executes it: a root that froze
    # an older bundle (or one whose frozen file no longer matches its recorded
    # sha256) drives that older code for every stage below, so the note belongs
    # in the run log, not only in `status` (2026-10-15).
    _snap = pipeline_snapshot_note(ctx)
    if _snap:
        print(f"[run] {_snap}")
    with ctx.lock("run"):
        # A setup that POSTPONED the venue-profile build must author it before
        # anything reads the rules; then the stages refuse to start on a venue
        # that still does not resolve, whatever --strict-venue says.
        _ensure_pending_venue_built(ctx, args)
        _apply_author_placeholder_override(ctx, args)
        venue_profile_of(ctx)
        # Before the pristine check and before ANY sandbox is materialized: a
        # root created before the 2026-12-10 layout rename moves its legacy
        # feedback areas once, and a root created before the guideline block
        # gains the template here, so every stage's non-revised/ copy carries
        # both. Each helper records its change in source_manifest, which is why
        # this must happen before pristine_integrity below.
        ensure_root_layout_for_command(ctx, "run")
        ensure_guideline_for_command(ctx, "run")
        try:
            quality_selection = _find_quality_selection(ctx, getattr(args, "only", "") or "")
        except (OSError, ValueError, TypeError) as exc:
            die(str(exc), code=2)
        if quality_selection is not None:
            _run_selected_quality(ctx, args, quality_selection)
            args._ran_quality_selection = True
            return True
        _cmd_run_locked(ctx, args)
    _R = ctx.rounds_count()
    if all(ctx.round_rec(r).get("status") == "done" for r in range(1, _R + 1)):
        return True
    # A valid pre-registered early stop is a deliberate end of the run: rounds
    # after the stopping round remain pending by design, and decide treats the
    # stopping round as the final answer (F29).
    _stop = state_dict(ctx.state.get("stopped_early"))
    if _stop:
        try:
            _after = int(_stop.get("after_round") or -1)
            _planned = int(_stop.get("planned_rounds") or -1)
        except (TypeError, ValueError, OverflowError):
            _after, _planned = -1, -1
        if (1 <= _after < _R and _planned == _R
                and all(ctx.round_rec(r).get("status") == "done"
                        for r in range(1, _after + 1))):
            return True
    return False


def _invocation_failure_state(ctx: Ctx, rounds=None) -> tuple:
    """(tolerated_ids, hard_ids) for this invocation's runs.

    A tolerated run is `done` (its best failed trial was promoted), so it is
    listed separately; a run still `failed` is a hard FAIL (no usable trial, or
    the policy is off). `rounds` restricts the scan to those round plans; None
    scans every run record (the journal finalization's response run is not in a
    round plan).
    """
    ids = []
    if rounds is None:
        ids = [r["id"] for r in ctx.runs()]
    else:
        for r in rounds:
            ids += [e["id"] for e in round_run_plan(ctx, r)]
            # `round_run_plan` deliberately excludes the judge wave and the
            # journal response run, but a judge that exhausted its budget with
            # no usable trial is a HARD failure of this invocation: leaving it
            # out made `--tolerate-fail` exit 0 ("no hard FAIL remains") over a
            # panel that never judged the round (F101).
            ids += [rec["id"] for rec in ctx.runs(kind="judge", round_no=r)]
            _response = ctx.run(rid_response(r))
            if _response is not None:
                ids.append(_response["id"])
    tolerated, hard = [], []
    for rid in dict.fromkeys(ids):
        rec = ctx.run(rid) or {}
        if rec.get("status") == "done" and rec.get("tolerated_fail"):
            tolerated.append(rid)
        elif rec.get("status") == "failed":
            # A run that never started, or is pending/stale, is incomplete,
            # not a FAIL: the collection mode still lets such an invocation
            # exit 0, while a failed run with no usable trial stays strict.
            hard.append(rid)
    return tolerated, hard


def _round_incomplete_recovery_code(ctx, r) -> str:
    """Recovery code from the round's structured blocked-author record (F27)."""
    try:
        for rec in ctx.runs(round_no=r):
            if isinstance(rec, dict) and rec.get("blocked_author_work"):
                return "BLOCKED_AUTHOR_WORK"
    except Exception:                                             # noqa: BLE001
        pass
    return "RETRY_EXHAUSTED"


def _round_incomplete_detail(ctx, r, default: str) -> str:
    """The round-exhaustion detail plus the stage cause recorded by drive_round."""
    try:
        rec = ctx.round_rec(int(r))
    except Exception:                                             # noqa: BLE001
        rec = None
    cause = rec.get("incomplete_detail") if isinstance(rec, dict) else None
    if cause:
        return f"{default}: {cause}"[:600]
    return default


def _invocation_may_exit_zero(ctx: Ctx, rounds=None) -> bool:
    """Should an incomplete invocation exit 0 (collection mode)?

    A hard FAIL (a run whose retries were exhausted with no usable trial) always
    keeps the invocation strict. A tolerated stage (best failed trial used), or
    -- for an incomplete selection with no failure at all -- the enabled
    collection mode, lets it exit 0; the result stays PROVISIONAL.
    """
    tolerated, hard = _invocation_failure_state(ctx, rounds)
    if hard:
        return False
    # An empty/incomplete invocation exits 0 only when a TOLERATED_FAIL trial
    # was actually recorded; `--tolerate-fail` alone is a policy, not a trial,
    # and must not convert an empty selection into a false "already complete".
    return bool(tolerated)


def _tolerated_invocation_note(ctx: Ctx, rounds=None) -> str:
    tolerated, _hard = _invocation_failure_state(ctx, rounds)
    if tolerated:
        return (f"{TOLERATED_FAIL_STATUS}: {', '.join(tolerated)} exhausted its retries; "
                f"the best failed trial was used, so the invocation continues but the "
                f"result is PROVISIONAL, never certified")
    return ("no hard FAIL remains; this incomplete invocation is a collection-mode warning "
            "(exit 0), not a completed run")


def _cmd_run_locked(ctx: Ctx, args) -> None:
    # Scalar CLI validation comes BEFORE backend discovery, root-state changes
    # and other runtime checks: an invalid --timeout must produce its usage
    # error (exit 2), not be masked by "agent executable not found" (exit 1).
    if args.timeout is not None and args.timeout < 0:
        die("--timeout must be a non-negative number of seconds", code=2)
    if getattr(args, "profile_timeout", None) is not None \
            and int(args.profile_timeout) < 0:
        die("--profile-timeout must be a non-negative number of seconds", code=2)
    # The per-session model-turn cap. It is a RUN property (like --timeout), not
    # a root property: the same root can be re-run with a different bound, and
    # the value this invocation used is recorded on every attempt record.
    _max_turns = getattr(args, "max_turns", DEFAULTS["max_turns"])
    if _max_turns < 0:
        die("--max-turns must be a non-negative number of turns", code=2)
    # Retry/parallelism/poll values are validated, never silently clamped: the
    # old max(0, ...)/max(1, ...)/max(2, ...) normalisation printed the RAW value
    # (jobs=0) while the driver used the clamped one, so the run banner and
    # state.json's run_policy disagreed with what actually ran.
    _jobs = int(getattr(args, "jobs", DEFAULTS["jobs"]))
    if _jobs < 1:
        die(f"--jobs must be >= 1, got {_jobs}", code=2)
    _retries = int(getattr(args, "retries", DEFAULTS["retries"]))
    if _retries < 0:
        die(f"--retries must be >= 0, got {_retries}", code=2)
    _backoff = int(getattr(args, "retry_backoff", DEFAULTS["retry_backoff"]))
    if _backoff < 0:
        die(f"--retry-backoff must be >= 0, got {_backoff}", code=2)
    _backoff_max = int(getattr(args, "retry_backoff_max", DEFAULTS["retry_backoff_max"]))
    if _backoff_max < 0:
        die(f"--retry-backoff-max must be >= 0, got {_backoff_max}", code=2)
    _poll = int(getattr(args, "poll", DEFAULTS["poll"]))
    if _poll < 1:
        die(f"--poll must be >= 1 second, got {_poll}", code=2)
    os.environ["PAPER_PIPELINE_MAX_TURNS"] = str(int(_max_turns))
    print(f"[run] turn cap: {int(_max_turns)} model turns per agent session "
          f"(PAPER_PIPELINE_MAX_TURNS; 0 = unlimited)")
    # A manual run has no orchestrator serving the sandbox's pre-flight client
    # (`_serve_selfcheck` runs only around a launched attempt), so the client
    # would wait for an answer that never comes. Stage the self-contained driver
    # bundle instead, exactly as the prompt's first command expects.
    if getattr(args, "manual", False) and not getattr(args, "agent_cmd", None):
        os.environ["PAPER_PIPELINE_SELFCHECK_COPY"] = "1"
    # The benchmark-only content-edit policy: a per-INVOCATION override of the
    # policy `setup` recorded. None means "use the root's config", so a plain
    # `run` cannot perturb a root it did not need to describe.
    # A parser default is True (the historical behaviour), so an override is
    # applied ONLY when the operator explicitly passed one of the pair. Without
    # this marker a plain `run` would re-enable a root `setup` made strict.
    ctx._insertions_override = (getattr(args, "insertions", True)
                                if getattr(args, "_insertions_explicit", False) else None)
    ctx._deletions_override = (getattr(args, "deletions", True)
                               if getattr(args, "_deletions_explicit", False) else None)
    # The prefer-rewrite mode is a setup/run policy too. An explicit
    # `--no-prefer…` must be able to turn it off for one invocation without
    # rewriting the root, so only an explicitly passed flag overrides.
    ctx._prefer_rewrite_override = (
        getattr(args, "prefer_rewrite_over_deletion")
        if getattr(args, "_prefer_rewrite_over_deletion_explicit", False) else None)
    ctx._prefer_repair_override = (
        getattr(args, "prefer_repair_over_manual")
        if getattr(args, "_prefer_repair_over_manual_explicit", False) else None)
    ctx._match_retention_override = (
        getattr(args, "match_rewrites_by_content_retention")
        if getattr(args, "_match_rewrites_by_content_retention_explicit", False)
        else None)
    # The prompt builders that assemble the shared content-edit policy block
    # have no `ctx`; record the invocation's repair-over-manual mode for them.
    set_prefer_repair_active(prefer_repair_over_manual(ctx))
    ctx._soft_deletions_override = (
        getattr(args, "soft_deletions")
        if getattr(args, "_soft_deletions_explicit", False) else None)
    # The failure policy is a run property like the content-edit policy: an
    # explicit pair overrides the root's record for THIS invocation, and an
    # absent pair keeps it. The module-level flag lets the console helpers that
    # have no `ctx` (the labels around a failed attempt) use the same mode.
    ctx._tolerate_fail_override = getattr(args, "tolerate_fail", None)
    set_tolerate_fail_active(tolerate_fail_of(ctx))
    _tol_note = ("on -- a stage that exhausts its retries is printed as TOLERATED_FAIL and its "
                 "BEST FAILED TRIAL is used (most required output files, then fewest FAIL "
                 "messages); the pipeline continues on it, the decision stays PROVISIONAL and "
                 "is never certified, and this invocation exits 0"
                 if tolerate_fail_of(ctx) else
                 "off -- an exhausted stage FAILS and leaves the round incomplete (exit 3)")
    print(f"[run] failure policy: {_tol_note}")
    _edit_note = content_edit_policy_note(ctx)
    if _edit_note:
        print(f"[run] content-edit policy: {_edit_note}")
    # `--no-track` covers BOTH the per-stage hook (postcheck -> track_after_stage)
    # and the round-close pass: the choice is recorded on the context BEFORE any
    # stage starts, so every accepted version is treated the same way.
    ctx.stage_tracking = not bool(getattr(args, "no_track", False))
    # The invocation-level champion-selection override. Each round records the
    # mode it actually used (`plan.champion_select`), so a later invocation that
    # omits the flag cannot relabel an auto-promoted round as judged.
    ctx._champion_select_override = str(getattr(args, "champion_select", None) or "")
    # Input-area names are canonical and never rewritten; nothing in the
    # pipeline moves them. The pristine original is the reference every sandbox
    # and judge copy comes from; if it no longer matches the setup-time manifest,
    # refuse to proceed.
    ok, detail = pristine_integrity(ctx)
    if not ok:
        die(f"pristine integrity check failed: {detail}\n"
            f"       Restore {ctx.pristine} (e.g. from your own copy of the corpus) or start a "
            f"fresh pipeline root with `setup`.")
    print(f"[run] pristine original: {detail}")

    _only_cold_start = parse_only_spec(getattr(args, "only", None))
    _template_stage_only = only_is_template_stage_only(_only_cold_start)
    if _template_stage_only:
        if journal_mode_of(ctx) not in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_INIT):
            die("--only conform is the "
                f"template-first stage of the transfer and init revision modes: this root's "
                f"revision mode is {journal_mode_of(ctx)!r}", code=2)
        only = _only_cold_start
    else:
        only = _only_cold_start
        if only is not None and only.is_everything():
            only = None                 # `--only all`: exactly a plain `run`
        if only is not None and only_names_explicit_stage(only, "conform") \
                and journal_mode_of(ctx) not in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_INIT):
            # A MIXED selection (`--only conform,review`) used to pass the
            # conform-only guard, print conform as selected, and then skip it
            # without a word. Refuse the unexecutable item instead.
            die(f"--only {getattr(args, 'only', None)!r} names conform, the template-first "
                f"stage, which runs only in the transfer and init revision modes: this root's "
                f"revision mode is {journal_mode_of(ctx)!r}", code=2)
        if only is not None:
            if journal_has_feedback(ctx):
                # The journal chain's stages are selectable exactly like the round
                # model's (feedback, concerns, review, audit, revise, integrate,
                # response). The safety rule is preserved at the SINK, not by
                # refusing the selection: the response letter and the
                # journal_submission/ package are assembled only by a plain `run`
                # once every stage of the chain is done.
                print(f"[run] --only {getattr(args, 'only', None)!r} in revision mode "
                      f"{journal_mode_of(ctx)!r}: the journal stages are selectable; the response "
                      f"letter and journal_submission/ are assembled only by a plain `run` once "
                      f"every stage of the chain is done.")
            resolve_judge_run_ids(ctx, only)    # `--only judge_t497f106d_j1`
            only.validate(ctx.rounds_count())
            validate_only_selectors(ctx, only)
            print(f"[run] --only {getattr(args, 'only', None)!r}: {only.describe()}; this invocation "
                  f"drives only the selected round(s), stage type(s) and session(s); a round whose "
                  f"other stages are still pending stays incomplete (resume with `run`, `--only …`, "
                  f"or `retry --run <ID>`)")

    # Prerequisite CHECKS come before any expensive session. The template-first
    # stage can launch an editing agent, so a broken pin, changed input or an
    # invalid/unknown --only selection must be refused first: `run --only 2:judge`
    # on a one-round root used to start the template agent and only then reject
    # the selection, and a broken pin was detected after the agent had run.
    perrs = pinned_integrity(ctx)
    if perrs:
        die("pinned champion content changed after it was registered:\n  - "
            + "\n  - ".join(perrs)
            + "\n       The content-addressed chain is broken; restore the pinned/ tree (or the "
              "state.json backup) before continuing, or start a fresh --root.")
    for note in raw_data_advisories(ctx):
        print(f"[run] WARNING: {note}")

    stale, blocking = reconcile_inputs(ctx)
    if blocking:
        die("a completed round depends on content that changed after the fact:\n  - "
            + "\n  - ".join(blocking)
            + "\n       Re-run the affected stage with `retry --run <ID>` (this invalidates that "
              "round and every later round), or start a fresh --root.")
    # Do NOT persist the stale/migrated state yet: all following prerequisite
    # and refusal checks (template-first conform context, producer/judge
    # backends, --only selection) must pass before a refused command mutates
    # state.json (F45). The print/save happens just before the round loop.
    backfill_round_raw_scores(ctx)

    # --- producer selection: the model/harness pair (the --agent shortcut is gone) ----
    _cli_harness = getattr(args, "agent_harness", None)
    _cli_model = getattr(args, "agent_model", None)
    _cli_model_name = getattr(args, "agent_model_name", None)
    _cli_api_key = getattr(args, "agent_model_api_key", None)
    _cli_prep = getattr(args, "agent_model_prep_json", None)
    _new_harness = (agent_choice(_cli_harness) if _cli_harness
                    else agent_choice(os.environ.get("PAPER_AGENT_HARNESS", "")))
    _raw_model = _cli_model or os.environ.get("PAPER_AGENT_MODEL")
    try:
        _new_model = agent_model_choice(_raw_model) if _raw_model else ""
    except ValueError as _model_exc:
        die(f"--agent-model: {_model_exc}", code=2)
    _new_model_name = _cli_model_name or os.environ.get("PAPER_AGENT_MODEL_NAME")
    _new_api_key = _cli_api_key or os.environ.get("PAPER_AGENT_MODEL_API_KEY")
    if (_cli_model_name or _cli_api_key or _cli_prep) and not _new_model:
        die("--agent-model-api-key / --agent-model-name / --agent-model-prep-json "
            "require an --agent-model endpoint URL")
    _new_prep = {}
    _new_prep_raw = _cli_prep or os.environ.get("PAPER_AGENT_MODEL_PREP_JSON")
    if _new_model and not agent_model_is_endpoint(_new_model):
        if _cli_model_name or _cli_api_key or _cli_prep:
            die("--agent-model-api-key / --agent-model-name / "
                "--agent-model-prep-json apply only to a custom endpoint URL passed "
                "as --agent-model, not to a named model")
        _new_model_name = _new_api_key = None
        _new_prep_raw = None
    elif _new_model:
        # The key never travels on an argv: the adapter reads this variable.
        if _new_api_key:
            os.environ["PAPER_AGENT_MODEL_API_KEY"] = _new_api_key
        if _new_model_name:
            os.environ["PAPER_AGENT_MODEL_NAME"] = _new_model_name
        if _new_prep_raw:
            try:
                _new_prep = json.loads(_new_prep_raw)
            except ValueError as exc:
                die(f"--agent-model-prep-json is not valid JSON: {exc}", code=2)
            if not isinstance(_new_prep, dict):
                die("--agent-model-prep-json must be a JSON object", code=2)
    agent_harness, agent_model = _agent_pair_from_options(_new_harness, _new_model)
    # An explicit --agent-cmd wins over --manual: a command the operator spelled
    # must never be silently replaced by manual waiting (same rule as the judge).
    manual = bool(getattr(args, "manual", False)) and not args.agent_cmd
    if manual:
        agent_label = "manual"
        cmd = None
    else:
        agent_label = agent_selection_label(agent_harness, agent_model)
        cmd = resolve_agent_model_cmd(
            agent_harness, agent_model, args.agent_cmd,
            api_key_env="PAPER_AGENT_MODEL_API_KEY",
            model_name=_new_model_name if agent_model_is_endpoint(agent_model) else None,
            prep_json=(json.dumps(_new_prep) if _new_prep
                       and agent_model_is_endpoint(agent_model) else None))
    # Only now may the template-first stage run (and start its agent).
    if _template_stage_only:
        _applicable = _ensure_template_stage_for_run(ctx, args, agent_command=cmd,
                                                     agent_label=agent_label)
        if not _applicable and not template_stage_record(ctx):
            # `--no-template-stage`: the stage was skipped BY CONFIGURATION, not
            # left pending, so exit 0 with the rounds still to run instead of
            # claiming a pending stage (exit 3).
            print("[run] the template-first stage does not apply to this root; the round(s) are "
                  "still pending -- run a plain `run` (or another --only selection) to continue "
                  "the chain")
            summarize(ctx)
            return
        die(f"the template-first stage is {'done' if template_stage_record(ctx) else 'pending'}; "
            f"the round(s) are still pending -- run a plain `run` (or another --only selection) "
            f"to continue the chain", code=3)
    if journal_mode_of(ctx) in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_INIT):
        _ensure_template_stage_for_run(ctx, args, agent_command=cmd, agent_label=agent_label)
    # `only` was parsed and fully validated BEFORE the template-first stage (see
    # above); nothing in the producer-selection block changes the selection.
    # A no-judge mode must be possible in EVERY pending round this invocation may
    # decide. Validate the target arms BEFORE the first expensive session, so an
    # existing root whose later round's mask is clear cannot fail after rounds of
    # work. An --only selection that does not ask for a round decision is exempt.
    _csel_pre = champion_select_of(ctx)
    if _csel_pre != "judge" and not journal_is_scoped(ctx):
        for _rr in range(1, ctx.rounds_count() + 1):
            if only is not None and not only.judge_step_in_full(_rr):
                continue
            if (ctx.round_get(_rr) or {}).get("status") == "done":
                continue
            auto_champion_vid(ctx, _rr, _csel_pre)
    if not manual and shutil.which(cmd[0]) is None:
        die(f"agent executable not found on PATH: {cmd[0]!r}\n"
            f"       use --agent-cmd '[\"...\"]' or PAPER_AGENT_CMD to point at your CLI, "
            f"or check --agent-harness/--agent-model"
            + agent_install_hint(cmd))
    # The judge panel is manual only when it is asked for explicitly, or when
    # NOTHING judge-specific was given and the production stages are manual: an
    # explicit --judge-agent-cmd must never be silently replaced by manual
    # waiting (it would also leave the judge wave with no timeout).
    # A concern-scoped major/minor run has NO judge panel: setup records
    # `champion_select: judge` from the historical default, but the round is
    # closed without one. Demanding a judge backend here aborted the whole run
    # on a nonexistent executable that would never be used.
    _csel_run = "revise" if journal_is_scoped(ctx) else champion_select_of(ctx)
    judge_harness = judge_model = judge_label = None
    _judge_name = None
    _judge_prep = {}
    _no_panel = (_csel_run != "judge" or journal_is_scoped(ctx)
                 or (only is not None and not any(
                     only.covers_round(r) and only.stage_selected(r, "judge")
                     for r in range(1, ctx.rounds_count() + 1))))
    if _no_panel:
        # No judge session exists in this invocation: do not require a judge
        # backend executable, and do not pretend a manual panel is waiting.
        judge_cmd, judge_manual = None, True
        judge_label = "skipped"
        # A selection that merely omits the judge wave has NOT auto-promoted
        # anything: only a no-judge champion mode does that (F045).
        if journal_is_scoped(ctx):
            _skip_note = "concern-scoped revision mode has no panel"
        elif _csel_run != "judge":
            _skip_note = (f"--champion-select {_csel_run} auto-promotes the revised "
                          f"submission (PROVISIONAL; no panel scores are produced)")
        else:
            _skip_note = ("this invocation's --only selection does not include the judge "
                          "wave; no panel scores are produced for it")
        print("[run] judge panel: SKIPPED -- " + _skip_note)
    else:
        _judge_cli_h = getattr(args, "judge_agent_harness", None)
        _judge_cli_m = getattr(args, "judge_agent_model", None)
        _judge_cli_name = getattr(args, "judge_agent_model_name", None)
        _judge_cli_key = getattr(args, "judge_agent_model_api_key", None)
        _judge_cli_prep = getattr(args, "judge_agent_model_prep_json", None)
        _judge_h = (
            agent_choice(_judge_cli_h) if _judge_cli_h
            else agent_choice(os.environ.get("PAPER_JUDGE_AGENT_HARNESS", "")))
        _raw_jm = _judge_cli_m or os.environ.get("PAPER_JUDGE_AGENT_MODEL")
        try:
            # The same validation the producer path applies: a userinfo/query
            # credential or a malformed endpoint URL must be refused here, not
            # carried into the adapter argv and the recorded judge command.
            _judge_m = agent_model_choice(_raw_jm) if _raw_jm else ""
        except ValueError as _jm_exc:
            die(f"--judge-agent-model: {_jm_exc}", code=2)
        _judge_name = _judge_cli_name or os.environ.get("PAPER_JUDGE_AGENT_MODEL_NAME")
        _judge_key = _judge_cli_key or os.environ.get("PAPER_JUDGE_AGENT_MODEL_API_KEY")
        if (_judge_cli_name or _judge_cli_key or _judge_cli_prep) and not _judge_m:
            die("--judge-agent-model-api-key / --judge-agent-model-name / "
                "--judge-agent-model-prep-json require a --judge-agent-model endpoint URL")
        _judge_prep = {}
        _judge_prep_raw = _judge_cli_prep or os.environ.get(
            "PAPER_JUDGE_AGENT_MODEL_PREP_JSON"
        )
        if _judge_m and not agent_model_is_endpoint(_judge_m):
            if _judge_cli_name or _judge_cli_key or _judge_cli_prep:
                die("--judge-agent-model-api-key / --judge-agent-model-name / "
                    "--judge-agent-model-prep-json apply only to a custom endpoint URL "
                    "passed as --judge-agent-model, not to a named model")
            _judge_name = _judge_key = None
            _judge_prep_raw = None
        elif _judge_m:
            if _judge_key:
                os.environ["PAPER_JUDGE_AGENT_MODEL_API_KEY"] = _judge_key
            if _judge_name:
                os.environ["PAPER_JUDGE_AGENT_MODEL_NAME"] = _judge_name
            if _judge_prep_raw:
                try:
                    _judge_prep = json.loads(_judge_prep_raw)
                except ValueError as exc:
                    die(f"--judge-agent-model-prep-json is not valid JSON: {exc}", code=2)
                if not isinstance(_judge_prep, dict):
                    die("--judge-agent-model-prep-json must be a JSON object", code=2)
        judge_manual = False
        if getattr(args, "judge_manual", False) and not args.judge_agent_cmd:
            # An explicit --judge-agent-cmd wins over --judge-manual: it must
            # never be silently replaced by manual waiting.
            judge_manual = True
            judge_cmd = None
            judge_label = "manual"
        elif _judge_h or _judge_m:
            judge_harness, judge_model = _agent_pair_from_options(_judge_h, _judge_m)
            judge_label = agent_selection_label(judge_harness, judge_model)
            judge_cmd = resolve_agent_model_cmd(
                judge_harness, judge_model, args.judge_agent_cmd,
                api_key_env="PAPER_JUDGE_AGENT_MODEL_API_KEY",
                model_name=_judge_name if agent_model_is_endpoint(judge_model) else None,
                prep_json=(json.dumps(_judge_prep) if _judge_prep
                           and agent_model_is_endpoint(judge_model) else None))
        elif args.judge_agent_cmd:
            judge_harness, judge_model = agent_harness, agent_model
            judge_label = agent_selection_label(judge_harness, judge_model)
            if agent_model_is_endpoint(agent_model):
                _judge_name = _new_model_name
                _judge_prep = _new_prep
            judge_cmd = resolve_agent_model_cmd(
                agent_harness, agent_model, args.judge_agent_cmd,
                api_key_env="PAPER_AGENT_MODEL_API_KEY",
                model_name=_new_model_name if agent_model_is_endpoint(agent_model) else None,
                prep_json=(json.dumps(_new_prep) if _new_prep
                           and agent_model_is_endpoint(agent_model) else None))
        else:
            judge_cmd = list(cmd) if cmd else None
            judge_manual = manual
            judge_harness, judge_model = agent_harness, agent_model
            judge_label = agent_label
            if agent_model_is_endpoint(agent_model):
                _judge_name = _new_model_name
                _judge_prep = _new_prep
        if not judge_manual and shutil.which(judge_cmd[0]) is None:
            die(f"judge agent executable not found on PATH: {judge_cmd[0]!r}\n"
                f"       fix --judge-agent-cmd/--judge-agent[-harness/-model] or drop "
                f"the override" + agent_install_hint(judge_cmd))
    # The optional cross-judge conflict audit (see write_round_judge_conflicts):
    # OFF by default (the LLM defect triage below covers the same ground); an
    # explicit --conflict-agent[-cmd] or PAPER_CONFLICT_AGENT_CMD turns the LLM
    # pass on, and the mechanical pass always runs.
    _conflict_choice = getattr(args, "conflict_agent", None)
    if _no_panel or getattr(args, "no_conflict_agent", False):
        conflict_cmd = None
        conflict_audit_on = False
    elif getattr(args, "conflict_agent_cmd", None):
        conflict_cmd = resolve_agent_cmd(_conflict_choice or "codex-lite",
                                         args.conflict_agent_cmd)
        conflict_audit_on = True
    elif _conflict_choice == "manual":
        conflict_cmd = None
        conflict_audit_on = False
    elif _conflict_choice:
        conflict_cmd = resolve_agent_cmd(_conflict_choice, None, use_env=False)
        conflict_audit_on = True
    else:
        _env_conflict = _conflict_agent_cmd_from_env(PAPER_CONFLICT_AGENT_ENV)
        conflict_cmd = _env_conflict if (_env_conflict
                                         and _conflict_cmd_usable(_env_conflict)) else None
        conflict_audit_on = conflict_cmd is not None
    if conflict_cmd is not None and shutil.which(str(conflict_cmd[0])) is None:
        die(f"conflict-audit agent executable not found on PATH: {conflict_cmd[0]!r}\n"
            f"       fix --conflict-agent-cmd/--conflict-agent or pass --no-conflict-agent"
            + agent_install_hint(conflict_cmd))
    # The LLM defect triage (diagnostic; see write_round_defect_triage) is OFF by
    # default. --defect-triage[-cmd] / PAPER_DEFECT_TRIAGE_CMD opts in explicitly.
    if _no_panel:
        defect_cmd, defect_src = None, "skipped (no judge panel to audit)"
    else:
        defect_cmd, defect_src = resolve_defect_triage_cmd(
            args, judge_cmd, judge_manual, ctx.state.get("defect_triage") or {})
    if defect_cmd is not None and shutil.which(str(defect_cmd[0])) is None:
        print(f"[defect-triage] WARNING: {defect_cmd[0]!r} is not on PATH; skipping the "
              f"LLM defect triage")
        defect_cmd, defect_src = None, "unavailable"
    # Record the backend the defect triage actually resolves (diagnostic only):
    # a later `decide` reuses the same one for the fingerprint-matched re-check.
    ctx.state["defect_triage"] = defect_triage_record(
        defect_cmd, defect_src, ctx.state.get("defect_triage") or {})
    # Say which backend the audit will use BEFORE the round spends hours on it:
    # the audit is OFF by default (explicit --defect-triage[-cmd] opts in), and an
    # operator who sees an unintended CLI here can stop the run now instead of
    # discovering it at the stage timeout.
    print(f"[run] LLM defect triage: {_backend_label(defect_cmd)} ({defect_src})"
          if defect_cmd else f"[run] LLM defect triage: off ({defect_src})")
    # C24 (recorded, not changed): producers and judges may be the SAME backend,
    # which makes the panel a self-consistency instrument. The operator kept one
    # Codex backend on 2026-09-21; the least the pipeline owes the reader is to
    # record it, so the decision is never mistaken for an independent measure.
    _record_agent_model = (_model_runtime.redact_endpoint_url(agent_model)
                           if agent_model_is_endpoint(agent_model) else agent_model)
    _record_judge_model = (_model_runtime.redact_endpoint_url(judge_model)
                           if agent_model_is_endpoint(judge_model) else judge_model)
    ctx.state["judge_provider"] = {
        "same_as_producer": bool(not judge_manual and cmd and judge_cmd == list(cmd)),
        "producer": (cmd[0] if cmd else None),
        "producer_harness": agent_harness,
        "producer_model": _record_agent_model,
        "producer_model_name": (None if not agent_model_is_endpoint(agent_model)
                                else _new_model_name),
        "producer_endpoint": (_record_agent_model
                              if agent_model_is_endpoint(agent_model) else None),
        "producer_prep_keys": sorted(_new_prep) if _new_prep else [],
        "judge": (judge_cmd[0] if judge_cmd else None),
        # The FULL judge argv, so `decide` can run the auxiliary audits on the
        # same harness and model without re-parsing the flags (and without
        # guessing a default model from the binary name).  Recorded ONLY when it
        # is replayable: `judge_provider` is published in decision.json, so a
        # custom argv carrying a credential must never be written there, and a
        # REDACTED argv must never be re-executed as if it were the command.
        "judge_argv": ([str(x) for x in judge_cmd]
                       if judge_cmd and [str(x) for x in redact_argv(judge_cmd)]
                       == [str(x) for x in judge_cmd] else None),
        "judge_harness": judge_harness,
        "judge_model": _record_judge_model,
        "judge_model_name": (None if not agent_model_is_endpoint(judge_model)
                             else _judge_name),
        "judge_endpoint": (_record_judge_model
                           if agent_model_is_endpoint(judge_model) else None),
        "judge_prep_keys": sorted(_judge_prep) if _judge_prep else [],
        "judge_manual": bool(judge_manual),
        "note": ("producer and judge resolve to the SAME backend: the panel measures the model "
                 "family's self-consistency as well as the packages; a different-family or human "
                 "judge (--judge-agent-harness/--judge-agent-model or --judge-agent-cmd) is the "
                 "documented way to remove that limit"),
    }
    if ctx.state["judge_provider"]["same_as_producer"]:
        print("[run] note: producers and judges use the same backend "
              f"({Path(str(cmd[0])).name}); this is recorded in decision.json "
              "(judge_provider) -- the panel is not an independent measure")
    timeout = args.timeout if args.timeout is not None else (0 if manual else DEFAULTS["timeout"])
    # ADOPTION comes after the command/timeout are known: an adopted run whose
    # postcheck fails on repairable bookkeeping gets its scoped repair session
    # (see sweep_artifacts), instead of being re-run from scratch.
    _adopted = sweep_artifacts(ctx, cmd=cmd, timeout=timeout)
    if _adopted:
        print(f"[run] adopted {len(_adopted)} run(s) whose completion signal already existed: "
              f"{', '.join(_adopted)}")
    # Automated sessions always get the default timeout, even when the
    # production stages run in manual mode (timeout=0 means "no timeout").
    judge_timeout = timeout
    if args.timeout is None and manual and not judge_manual:
        judge_timeout = DEFAULTS["timeout"]
    if not manual:
        print(f"[run] agent command: {' '.join(redact_argv(cmd))}")
    if judge_manual or judge_cmd != cmd:
        print("[run] judge sessions: " + ("manual" if judge_manual else " ".join(redact_argv(judge_cmd))))
    retries = _retries
    retry_backoff = _backoff
    retry_backoff_max = _backoff_max
    # A custom --agent-cmd/PAPER_AGENT_CMD bypasses model selection entirely:
    # recording the endpoint/model/prep as if they were active made the
    # invocation trace false for those runs (F194). Mark them ignored.
    _custom_agent_cmd = bool(_agent_cmd_override(getattr(args, "agent_cmd", None),
                                                 use_env=True))
    _custom_judge_cmd = bool(_agent_cmd_override(getattr(args, "judge_agent_cmd", None),
                                                use_env=True))
    ctx.state["run_policy"] = {
        "agent": agent_label,
        "agent_harness": agent_harness,
        "agent_model": _record_agent_model,
        "agent_model_name": _new_model_name if agent_model_is_endpoint(agent_model) else None,
        "agent_endpoint": (_record_agent_model
                           if agent_model_is_endpoint(agent_model) else None),
        "agent_model_prep_keys": sorted(_new_prep) if _new_prep else [],
        # Values stay recorded (the pair still labels the run), but an ignored
        # flag says a custom --agent-cmd bypassed them (F194).
        "agent_model_ignored": ("--agent-cmd" if _custom_agent_cmd else None),
        "agent_legacy": None,
        "judge_agent": judge_label,
        "judge_agent_harness": judge_harness,
        "judge_agent_model": _record_judge_model,
        "judge_agent_model_name": (None if not agent_model_is_endpoint(judge_model)
                                   else _judge_name),
        "judge_agent_model_prep_keys": sorted(_judge_prep) if _judge_prep else [],
        "judge_agent_model_ignored": ("--judge-agent-cmd" if _custom_judge_cmd else None),
        "jobs": _jobs, "timeout": timeout,
        "judge_timeout": judge_timeout, "retries": retries,
        "attempts_per_run": retries + 1,
        "retry_backoff": retry_backoff,
        "retry_backoff_max": retry_backoff_max,
        "tolerate_fail": "on" if tolerate_fail_of(ctx) else "off",
        "set": utcnow()}
    ctx.save_state()
    retry_note = (f"attempts/run={retries + 1} (retries={retries}, exponential backoff "
                  f"{retry_backoff}s..{retry_backoff_max}s)"
                  if retries else "no automatic retry (--retries 0)")
    # The label names the PRESET the run was configured with; a custom
    # --agent-cmd/PAPER_AGENT_CMD replaces the executable that actually runs.
    # Printing only the preset made the banner claim `agent=dsh/deepseek-flash`
    # while the stages ran an entirely different command (recorded truthfully
    # in run_policy.agent_model_ignored, but invisible in the log).
    _agent_override = _agent_cmd_override(getattr(args, "agent_cmd", None), use_env=True)
    _agent_shown = agent_label
    if _agent_override:
        _shown_cmd = " ".join(Path(str(x)).name for x in _agent_override[:2])[:90]
        _agent_shown = f"{agent_label} [preset label; runs {_shown_cmd}]"
    _timeout_shown = f"{timeout}s" if timeout else "none"
    _judge_timeout_shown = f"{judge_timeout}s" if judge_timeout else "none"
    print(f"[run] jobs={_jobs} timeout={_timeout_shown} "
          f"judge-timeout={_judge_timeout_shown} {retry_note} "
          f"rounds={ctx.rounds_count()} judges/version={judges_config_note(ctx)} "
          f"integrators={integrators_config_note(ctx)} "
          f"champion-select={champion_select_of(ctx)} "
          f"agent={_agent_shown}")
    # The optional `docx` CLI is offered to every agent in every stage (see
    # DOCX_CLI_RULE). It is never required, but the operator should be able to
    # see from the run log whether the agents can actually reach it.
    print("[run] optional `docx` CLI for the agents: "
          + ("available on PATH (`docx read/render/diff/validate/...`; optional, never required)"
             if docx_cli_available() else
             "NOT on PATH -- the prompts tell the agents to use the other tools instead"))
    # The Zotero reference-tooling policy (setup --zotero) decides how far the
    # agent sessions may go; the operator must see the effective mode in the run
    # log, and an `apply` run -- the only mode that can write to the operator's
    # remote library -- says so loudly.
    _zot_mode = zotero_mode_of(ctx)
    if _zot_mode == "off":
        _zot_note = ("off -- no Zotero tooling (`zot` CLI, MCP service or skill); live fields "
                     "stay on the skills' manual route")
    else:
        _zot_on_path = ("the `zot` CLI (route 1) is on PATH" if zot_cli_available()
                        else "the `zot` CLI (route 1) is NOT on PATH")
        if _zot_mode == "apply":
            _zot_note = ("apply -- citation edits AND single-field library updates are allowed "
                         "(propose-then-verify via the `zot` CLI, --last-modified auto); this "
                         f"WRITES TO YOUR REMOTE ZOTERO ACCOUNT ({_zot_on_path})")
        elif _zot_mode == "edit":
            _zot_note = ("edit -- citation edits in the revised copy are allowed; the Zotero "
                         f"library stays read-only ({_zot_on_path})")
        else:
            _zot_note = ("read -- read-only reference resolution (`zot` CLI, then MCP service, "
                         f"then skill); no citation edits ({_zot_on_path})")
    print(f"[run] zotero reference tooling:  {_zot_note}")
    # The docx->pdf converter the prompts ask for FIRST (see the visual rule):
    # `docx2pdf.sh`, falling back to the docx-converter MCP tool and then to
    # the other renderers.
    if shutil.which("docx2pdf.sh"):
        first_choice = ("docx2pdf.sh -- agents run it before any other converter")
    elif mcp_server_configured(DOCX_MCP_SERVER):
        argv = [str(a) for a in (cmd or [])]
        if manual:
            note = "; manual mode: YOUR session approves the call, so no override is needed"
        elif any(o in argv for o in configured_mcp_approvals()):
            note = "; pre-approved for the agent with the -c MCP approval override"
        else:
            # Only the codex preset carries the `-c` overrides, and they are
            # codex's own mechanism: a custom command, or a preset that is not
            # codex (claude, dsh), reaches the servers through ITS OWN
            # configuration instead -- which this probe cannot see, so it says
            # what it actually knows.
            if getattr(args, "agent_cmd", None) or os.environ.get("PAPER_AGENT_CMD"):
                note = ("; NOTE: this argv carries no MCP approval override "
                        "(--agent-cmd/PAPER_AGENT_CMD was given), so the call may be denied")
            else:
                note = (f"; NOTE: the {str(getattr(args, 'agent', '') or 'selected')} preset "
                        f"carries no MCP approval override (only the codex one adds them; a CLI's "
                        f"own configuration decides which MCP servers it reaches), so the call "
                        f"may be denied")
        first_choice = (f"the {DOCX_MCP_SERVER} MCP tool (`{DOCX_MCP_TOOL}`) -- the fallback when "
                        f"docx2pdf.sh is not on PATH{note}")
    else:
        first_choice = ("NONE of the Word-fidelity converters is available -- the prompts tell the "
                        "agents to record the limitation instead of claiming a visual check")
    print(f"[run] preferred docx->pdf converter for the agents: {first_choice}")

    if stale:
        print(f"[run] {len(stale)} run(s) marked stale by the content check: {', '.join(stale)}")
    if stale or getattr(ctx, "_corpus_provenance_migrated", False):
        ctx.save_state()

    R = ctx.rounds_count()
    if R < 1:
        die("pipeline_config.json records no rounds; re-run `setup` with --rounds >= 1")
    if journal_is_scoped(ctx):
        # Options 3/4: ONE concern-scoped round, no judge panel, no rewrite, then
        # the response letter (when required) and the submission package.
        print(f"[run] journal revision mode: {journal_mode_of(ctx)} "
              f"(option {JOURNAL_MODES[journal_mode_of(ctx)]['option']}) -- "
              f"{JOURNAL_MODES[journal_mode_of(ctx)]['label']}")
        if ctx.round_rec(1).get("status") == "done":
            print(f"[run] round 1 is already complete: {ctx.round_rec(1).get('champion')}")
        else:
            ok, paused = drive_round(ctx, 1, cmd=cmd, timeout=timeout, jobs=args.jobs,
                                     retries=retries, manual=manual, nowait=args.no_wait,
                                     poll=args.poll, judge_cmd=judge_cmd,
                                     judge_manual=judge_manual, judge_timeout=judge_timeout,
                                     conflict_cmd=conflict_cmd,
                                     conflict_agent=conflict_audit_on,
                                     defect_cmd=defect_cmd,
                                     retry_backoff=retry_backoff,
                                     retry_backoff_max=retry_backoff_max,
                                     redline=not getattr(args, "no_redline", False),
                                     track=not getattr(args, "no_track", False),
                                     only=only)
            ctx.save_state()
            if not ok:
                summarize(ctx)
                if paused:
                    print("[run] manual mode: prompts printed above; nothing was executed by the "
                          "orchestrator. Re-run `run --manual` after your agents finish.")
                    # No round completed: exit 3 (the documented "round
                    # incomplete" status), not 0. A manual pause is a resumable
                    # interruption; the general branch below does the same.
                    _pause_detail = ("manual mode paused before any session ran; the "
                                     "round is incomplete and resumable")
                    record_manual_pause(ctx, [1], detail=_pause_detail)
                    # A deliberate pause is not a non-certified verdict: keep the
                    # exit status 3 but do not let the boundary record it as a
                    # retry exhaustion / warning-threshold failure.
                    globals()["LAST_VERDICT"] = {
                        "command": "run", "code": 3, "manual_pause": True,
                        "message": _pause_detail, "outputs": [str(ctx.root)]}
                    sys.exit(3)
                ctx.round_rec(1)["status"] = "pending"
                ctx.save_state()
                keep_failed_sandboxes(ctx, manual=manual)
                print(f"[run] the {journal_mode_of(ctx)} revision is incomplete; progress is "
                      f"saved. Resume with `run --root {shlex.quote(str(ctx.root))}` or reset one run with "
                      f"`retry --run <ID>`.")
                if _invocation_may_exit_zero(ctx, [1]):
                    record_incomplete_round(
                        ctx, [1], tolerated=True,
                        detail="the invocation tolerated a failed first round trial",
                    )
                    print(f"[run] {_tolerated_invocation_note(ctx, [1])}.")
                    return
                record_incomplete_round(
                    ctx, [1], detail=_round_incomplete_detail(
                        ctx, 1,
                        "the first round did not finish after its bounded retries"),
                )
                sys.exit(3)
        if only is not None:
            # The response letter/audit/repair run in the FINALIZATION phase, not
            # in the round DAG. A selection that names one of them must drive
            # that phase, not print "only a plain run" and exit 0 (F010).
            _final_stages = ("response", "response_audit", "response_repair")
            if not any(only_names_explicit_stage(only, _s) for _s in _final_stages):
                print(f"[run] --only {getattr(args, 'only', None)!r}: the response letter and "
                      f"journal_submission/ are assembled only by a plain `run` once the "
                      f"{journal_mode_of(ctx)} revision is complete.")
                summarize(ctx)
                return
            if not journal_needs_response(ctx):
                die(f"--only names a response stage, but the {journal_mode_of(ctx)} revision "
                    f"mode has no response-to-reviewers deliverable", code=2)
        ok, paused = drive_journal_finalize(ctx, cmd=cmd, timeout=timeout, jobs=args.jobs,
                                            retries=retries, manual=manual, nowait=args.no_wait,
                                            poll=args.poll, retry_backoff=retry_backoff,
                                            retry_backoff_max=retry_backoff_max)
        ctx.save_state()
        if not ok:
            summarize(ctx)
            if paused:
                print("[run] manual mode: prompts printed above; nothing was executed by the "
                      "orchestrator. Re-run `run --manual` after your agents finish.")
                _pause_detail = ("manual mode paused in journal finalization; the "
                                 "response/submission stage is incomplete and resumable")
                record_manual_pause(ctx, [], detail=_pause_detail)
                globals()["LAST_VERDICT"] = {
                    "command": "run", "code": 3, "manual_pause": True,
                    "message": _pause_detail, "outputs": [str(ctx.root)]}
                sys.exit(3)
            print(f"[run] the {journal_mode_of(ctx)} revision itself is complete, but the "
                  f"response/submission stage did not finish; re-run `run` (or "
                  f"`retry --run {rid_response(1)}`) to finish it.")
            if _invocation_may_exit_zero(ctx):
                record_incomplete_round(
                    ctx, [], tolerated=True,
                    detail="the invocation tolerated a failed journal-finalization trial",
                )
                print(f"[run] {_tolerated_invocation_note(ctx)}.")
                return
            record_incomplete_round(
                ctx, [], detail="the journal finalization did not finish",
            )
            sys.exit(3)
        summarize(ctx)
        return
    driven = []                      # the rounds this invocation actually drove
    for r in range(1, R + 1):
        if only is not None and not only.covers_round(r):
            print(f"[run] round {r}/{R} NOT selected by --only ({getattr(args, 'only', None)!r}): "
                  f"nothing of its plan is started in this invocation")
            continue
        if only is not None and not only.selects_round(ctx, r):
            print(f"[run] round {r}/{R} has none of the selected session(s) "
                  f"({getattr(args, 'only', None)!r}): it plans "
                  f"{', '.join(session_id_of_entry(e) for e in round_run_plan(ctx, r))}; "
                  f"nothing of it is started in this invocation")
            continue
        rrec = ctx.round_rec(r)
        if rrec.get("status") == "done":
            print(f"[run] round {r}/{R} already complete: champion {rrec.get('champion')} "
                  f"pinned at {rrec.get('pin_path')}")
            continue
        ok, paused = drive_round(ctx, r, cmd=cmd, timeout=timeout, jobs=args.jobs,
                                 retries=retries, manual=manual, nowait=args.no_wait,
                                 poll=args.poll, judge_cmd=judge_cmd,
                                 judge_manual=judge_manual, judge_timeout=judge_timeout,
                                 conflict_cmd=conflict_cmd,
                                 conflict_agent=conflict_audit_on,
                                 defect_cmd=defect_cmd,
                                 retry_backoff=retry_backoff,
                                 retry_backoff_max=retry_backoff_max,
                                 redline=not getattr(args, "no_redline", False),
                                 track=not getattr(args, "no_track", False),
                                 only=only)
        driven.append(r)
        ctx.save_state()
        if not ok:
            summarize(ctx)
            if paused:
                print("[run] manual mode: prompts printed above; nothing was executed by the "
                      "orchestrator. Re-run `run --manual` after your agents finish.")
                # No round completed: exit 3 (the documented "round incomplete"
                # status), not 0. A manual pause is a resumable interruption.
                _pause_detail = ("manual mode paused before any session ran; the round "
                                 "is incomplete and resumable")
                record_manual_pause(ctx, [r], detail=_pause_detail)
                globals()["LAST_VERDICT"] = {
                    "command": "run", "code": 3, "manual_pause": True,
                    "message": _pause_detail, "outputs": [str(ctx.root)]}
                sys.exit(3)
            # Honest state: the round is waiting again, not "active".
            ctx.round_rec(r)["status"] = "pending"
            ctx.save_state()
            keep_failed_sandboxes(ctx, manual=manual)
            print(f"[run] round {r} is incomplete; progress is saved. Resume with "
                  f"`run --root {shlex.quote(str(ctx.root))}` (a fresh invocation grants every failed run a "
                  f"fresh retry budget) or reset a single run with `retry --run <ID>`.")
            if _invocation_may_exit_zero(ctx, [r]):
                record_incomplete_round(
                    ctx, [r], tolerated=True,
                    detail="the invocation tolerated a failed round %d trial" % r,
                )
                print(f"[run] {_tolerated_invocation_note(ctx, [r])}. "
                      f"Nothing after it was driven.")
                break
            _inc_detail = _round_incomplete_detail(
                ctx, r,
                "round %d did not finish after its bounded retries" % r)
            _inc_code = _round_incomplete_recovery_code(ctx, r)
            record_incomplete_round(
                ctx, [r], detail=_inc_detail, code=_inc_code,
            )
            sys.exit(3)
        # C28: the pre-registered no-progress stop. A round whose champion is its
        # own base (A1) demonstrably improved nothing, and under this measurement
        # design the next round's expected gain is ~0 while it costs a full pool
        # plus a judge wave. The streak is derived from the round records, so a
        # resumed run reaches the same conclusion.
        streak = 0
        for rr in range(int(r), 0, -1):
            rec_rr = ctx.round_rec(rr)
            if rec_rr.get("status") != "done":
                continue
            sel_rr = rec_rr.get("selection") or {}
            ranking = sel_rr.get("ranking") or []
            base_row = next((row for row in ranking if row.get("is_base")), None)
            champ_row = next(
                (row for row in ranking if row.get("id") == sel_rr.get("champion")), None)

            def measurable(row):
                return no_progress_measure(row)

            # The content digest may select a challenger when every measurable
            # term ties. That is a deterministic identity choice, not evidence
            # of progress, so it must not defeat the pre-registered stop.
            champ_key, base_key = measurable(champ_row), measurable(base_row)
            if str(sel_rr.get("champion")) == A1_ID \
                    or (champ_key is not None and base_key is not None
                        and champ_key >= base_key):
                streak += 1
            else:
                break
        # The same guarded conversion the decision report uses: an Infinity
        # value means "off", never an OverflowError at the end of a round (F11).
        stop_k = config_stop_after_no_progress(cfg=ctx.cfg)
        more_rounds = any(rr > r and (only is None or only.covers_round(rr))
                          for rr in range(1, R + 1))
        if stop_k and streak >= stop_k and more_rounds:
            ctx.state["stopped_early"] = {
                "after_round": int(r), "planned_rounds": int(R),
                "no_progress_streak": streak,
                "rule": f"--stop-after-no-progress {stop_k}",
                "reason": ("the last round(s) pinned the incumbent base -- no demonstrable, "
                           "non-regressing progress -- or selected a challenger only on the "
                           "digest tie-break, with no measurable gain. Further rounds are "
                           "expected to cost a pool and a judge wave without improving the "
                           "panel's measurable result"),
                "at": utcnow(),
            }
            ctx.save_state()
            print(f"[run] STOPPING EARLY after round {r}/{R}: {streak} consecutive round(s) "
                  f"showed no measurable improvement over their base ({stop_k} configured). "
                  f"`decide` will treat round {r} as the final answer and record the stop in "
                  f"decision.json.")
            break

    # The response/response_audit/response_repair stages of a transfer/resubmit
    # run are FINALIZATION stages: they exist on the run record but not in a
    # round plan, so `--only response_audit` matched nothing and silently ran
    # nothing (F024). Drive the finalization when the selection names one of
    # them; a plain `run` still drives it once every round is done.
    _only_final = (only is None
                   or any(only_names_explicit_stage(only, _s) for _s in
                          ("response", "response_audit", "response_repair")))
    if journal_mode_of(ctx) in (JOURNAL_MODE_TRANSFER, JOURNAL_MODE_RESUBMIT) and _only_final:
        R = journal_finalization_round(ctx)
        if all(ctx.round_rec(r).get("status") == "done" for r in range(1, R + 1)):
            ok, paused = drive_journal_finalize(ctx, cmd=cmd, timeout=timeout, jobs=args.jobs,
                                                retries=retries, manual=manual, nowait=args.no_wait,
                                                poll=args.poll, retry_backoff=retry_backoff,
                                                retry_backoff_max=retry_backoff_max)
            ctx.save_state()
            if not ok:
                summarize(ctx)
                if paused:
                    print("[run] manual mode: prompts printed above; nothing was executed by the "
                          "orchestrator. Re-run `run --manual` after your agents finish.")
                    _pause_detail = ("manual mode paused in journal finalization; the "
                                     "response/submission stage is incomplete and resumable")
                    record_manual_pause(ctx, [], detail=_pause_detail)
                    globals()["LAST_VERDICT"] = {
                        "command": "run", "code": 3, "manual_pause": True,
                        "message": _pause_detail, "outputs": [str(ctx.root)]}
                    sys.exit(3)
                print(f"[run] the rounds are complete, but the journal finalization did not "
                      f"finish; re-run `run` (or `retry --run {rid_response(R)}`) to finish it.")
                if _invocation_may_exit_zero(ctx):
                    record_incomplete_round(
                        ctx, [], tolerated=True,
                        detail="the invocation tolerated a failed journal-finalization trial",
                    )
                    print(f"[run] {_tolerated_invocation_note(ctx)}.")
                else:
                    record_incomplete_round(
                        ctx, [], detail="the journal finalization did not finish",
                    )
                    sys.exit(3)
        else:
            print(f"[run] journal mode {journal_mode_of(ctx)!r}: the response letter and the "
                  f"submission package are assembled once EVERY round is complete; finish the "
                  f"pending round(s) and re-run.")

    print()
    summarize(ctx)
    print("[run] per-round champions:")
    for r in range(1, R + 1):
        rrec = ctx.round_rec(r)
        print(f"  round {r}: champion={rrec.get('champion')}  "
              f"field={len(rrec.get('field') or [])}  "
              f"{rrec.get('scores_per_version')} scores/version  "
              f"winner={rrec.get('winner_dir') or rrec.get('pin_path')}")
    selected = ([r for r in range(1, R + 1) if only.covers_round(r)]
                if only is not None else list(range(1, R + 1)))
    if only is not None and not driven:
        # Nothing was driven. Two very different situations hide behind that:
        #
        #   * every round the selection COVERS is already complete -- re-running a
        #     finished `--only` selection (`--only 1:judge` after round 1 was
        #     decided) is a successful NO-OP: it reports what is complete and what
        #     is still pending, and exits 0, exactly like a plain `run` on a
        #     finished root;
        #   * the selection covers a round that still needs work but could not
        #     start anything in it (a roundless `--only wsent1` on a root where no
        #     pending round has wsent1): that is an incomplete invocation, so it says
        #     so and exits non-zero.
        covered_pending = [r for r in range(1, R + 1)
                           if only.covers_round(r) and ctx.round_rec(r).get("status") != "done"]
        if covered_pending:
            print(f"[run] --only {getattr(args, 'only', None)!r} selected no session of the "
                  f"round(s) that still need work ({', '.join(str(r) for r in covered_pending)}): "
                  f"nothing was started in this invocation.")
            if _invocation_may_exit_zero(ctx, covered_pending):
                print(f"[run] {TOLERATED_FAIL_STATUS}: the empty selection is an "
                      f"incomplete invocation, not a hard FAIL (exit 0).")
                # Never fall through to "already complete": the round is still
                # pending, and that message contradicted the summary.
                return
            # The CLI's exit-3 path assumes the incomplete-round event was
            # recorded where the verdict was produced; this bare exit recorded
            # nothing and the recovery section said "failed" with no events.
            record_incomplete_round(
                ctx, covered_pending,
                detail=f"--only {getattr(args, 'only', None)!r} selected no session "
                       f"in the round(s) that still need work")
            sys.exit(3)
        print(f"[run] --only {getattr(args, 'only', None)!r}: round(s) "
              f"{', '.join(str(r) for r in selected) or '(none)'} of {R} are already complete -- "
              f"nothing to do in this invocation")
    if only is not None and len(selected) < R:
        print(f"[run] --only ran round(s) {', '.join(str(r) for r in selected)} of {R}; round "
              f"{R} champion is the final answer once every configured round is complete. "
              f"Next: python {Path(sys.argv[0]).name} run --root {shlex.quote(str(ctx.root))} "
              f"(or `decide` when all rounds are done)")
    elif all(ctx.round_rec(r).get("status") == "done" for r in range(1, R + 1)):
        print(f"[run] round {R} champion is the final answer. "
              f"Next: python {Path(sys.argv[0]).name} decide --root {shlex.quote(str(ctx.root))}")
    else:
        pending = [r for r in range(1, R + 1) if ctx.round_rec(r).get("status") != "done"]
        if tolerate_fail_of(ctx):
            print(f"[run] {TOLERATED_FAIL_STATUS}: round(s) {', '.join(str(r) for r in pending)} "
                  f"are still incomplete; this invocation is a collection-mode warning "
                  f"(exit 0), but no champion is the final answer yet. Resume with `run` "
                  f"(or `retry --run <ID>`).")
        else:
            print(f"[run] round(s) {', '.join(str(r) for r in pending)} are still incomplete; "
                  f"resume with `run` (or `retry --run <ID>`) before `decide`.")


def summarize(ctx: Ctx) -> None:
    counts = {}
    for rec in ctx.runs():
        counts[(rec["kind"], rec["status"])] = counts.get((rec["kind"], rec["status"]), 0) + 1
    if counts:
        print("[summary] " + ", ".join(f"{k}:{n} {st}" for (k, st), n in sorted(counts.items())))
    rlines = [f"round {r}: {ctx.round_get(r).get('status')} "
              f"champion={ctx.round_get(r).get('champion')}"
              for r in range(1, ctx.rounds_count() + 1)]
    if rlines:
        print("[summary] " + " | ".join(rlines))


COMPACT_MODES = ("auto", "reflink", "copy", "hardlink", "prune-only", "off")
COMPACT_SUBTREES = ("base", "non-revised")


def _compact_cp(src: Path, dst: Path, mode: str) -> list:
    """The exact argv list that materializes `dst` from `src` (logged verbatim).

    `hardlink` is accepted as a deprecated alias for `copy`: the pipeline's own
    read/hash guards reject multiply-linked files (F02), so a hardlinked
    compaction tree broke the next status/retry/run freshness check. A full
    `cp -a` copy keeps independent inodes and is always safe; `reflink` is used
    only when the filesystem supports copy-on-write.
    """
    if mode == "reflink":
        return ["cp", "-a", "--reflink=always", str(src) + "/.", str(dst) + "/"]
    return ["cp", "-a", str(src) + "/.", str(dst) + "/"]


def _compact_sha256(p: Path) -> str:
    """SHA-256 of a regular file, ALLOWING nlink>1 (legacy compacted trees).

    `sha256_file` refuses a multiply-linked file on purpose (staging
    evidence); compaction now copies with independent inodes (F02), but a tree
    compacted by an older hardlink run may still have nlink>1, so the digest is
    recomputed here with the same O_NOFOLLOW read and no link-count gate.
    """
    fd = os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_NONBLOCK", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(f"not a regular file: {p}")
        h = hashlib.sha256()
        with os.fdopen(fd, "rb", closefd=False) as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    finally:
        os.close(fd)


def _compact_tree_digest(dirp: Path) -> str:
    """Content digest that does NOT refuse multiply-linked files.

    `hash_manifest` deliberately rejects a tree with hardlinks (staging
    evidence), but a legacy compacted tree may still contain them, so
    verification needs the same walk without the link-count guard.
    """
    files = {}
    links = {}
    for p in sorted(Path(dirp).rglob("*")):
        rel = p.relative_to(dirp).as_posix()
        if p.is_symlink():
            try:
                links[rel] = os.readlink(p)
            except OSError:
                links[rel] = "<unreadable>"
        elif p.is_file():
            files[rel] = _compact_sha256(p)
    return manifest_digest({"files": files, "count": len(files),
                           "symlinks": links})


def _compact_bytes(path: Path) -> int:
    """Apparent bytes under `path`, counting a hardlinked inode ONCE.

    The compaction record claimed 0/0 forever; a plain `st_size` sum would also
    count the SAME inode twice after a hardlink pass and report no saving.
    """
    total, seen = 0, set()
    try:
        for p in Path(path).rglob("*"):
            if p.is_symlink():
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            key = (st.st_dev, st.st_ino)
            if key in seen:
                continue
            seen.add(key)
            total += int(st.st_size)
    except OSError:
        return total
    return total


def _write_compaction_record(root: Path, result: dict) -> None:
    reports = Path(root) / "reports"
    try:
        reports.mkdir(parents=True, exist_ok=True)
        write_json_atomic(reports / "compaction.json", result)
        write_text_atomic(reports / "compaction.log",
                          "\n".join(c["command"] for c in result.get("commands") or [])
                          + "\n")
    except OSError as exc:
        result.setdefault("errors", []).append(f"could not write the compaction record: {exc}")


def compact_runs(root: Path, mode: str = "auto", keep_latest: int | None = None) -> dict:
    """Reclaim `runs/` space AFTER a successful run-decide (2026-12-13).

    Linking during a run is unsafe -- a shared inode turns one chmod or one
    in-place write into corruption of the canonical copy and every sibling
    sandbox -- but at the very end no stage will write again, so the identical
    `base/`/`non-revised/` trees can share storage:

    * `reflink` (preferred when the filesystem supports it) keeps INDEPENDENT
      inodes with copy-on-write, so a later `retry` cannot corrupt the source;
    * `copy` (auto's fallback when reflink is unavailable) copies with `cp -a`,
      keeping independent inodes. `hardlink` is a deprecated alias for `copy`:
      the pipeline's integrity readers refuse multiply-linked files, so a
      hardlinked tree failed the next verification pass (F02);
    * `prune-only` deletes the failed-attempt sandboxes beyond `keep_latest`.
      A plain `auto`/`reflink`/`copy`/`hardlink` compact does NOT delete them:
      an explicit `--compact-keep-latest N` is the operator's request to prune.

    Every command is printed and logged verbatim, because the operator must be
    able to reproduce (or undo) exactly what happened.
    """
    root = Path(root)
    runs_dir = root / "runs"
    result = {"mode": mode, "commands": [], "groups": 0, "relinked": 0,
              "pruned": [], "errors": [], "bytes_before": 0, "bytes_after": 0}
    if mode == "off" or not runs_dir.is_dir():
        return result
    result["bytes_before"] = _compact_bytes(runs_dir)
    if mode == "auto":
        probe = runs_dir / ".compact-probe"
        try:
            write_text_atomic(probe, "probe")
            tmp = runs_dir / ".compact-probe-copy"
            rc = subprocess.run(["cp", "-a", "--reflink=always", str(probe), str(tmp)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            mode = "reflink" if rc.returncode == 0 else "copy"
        except OSError:
            mode = "copy"
        finally:
            for q in (runs_dir / ".compact-probe", runs_dir / ".compact-probe-copy"):
                try:
                    q.unlink()
                except OSError:
                    pass
        result["mode"] = mode
    # 1. prune the failed attempts first (they are never read again).  Only an explicit
    # request deletes them: `prune-only`, or a supplied `--compact-keep-latest N`.  Running
    # `auto` used to prune ALL of them (the flag defaulted to 0), silently discarding the
    # attempt archives `prune-only` documents and the retry code keeps as history.
    limit: int | None = None
    if mode == "prune-only":
        limit = 0 if keep_latest is None else int(keep_latest)
    elif keep_latest is not None:
        limit = int(keep_latest)
    if limit is not None:
        if limit < 0:
            raise ValueError("--compact-keep-latest must be >= 0")
        # A collision-suffixed archive (`..._try3_failed-2`) is the same history: the glob
        # must include it or a prune silently leaves that copy behind.
        failed = sorted(runs_dir.glob("*_try*_failed*"),
                        key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True)
        failed = [p for p in failed if p.is_dir()]
        for p in failed[limit:]:
            rmtree_force(p, ignore_errors=True)
            result["pruned"].append(p.name)
            print(f"[compact] pruned {p.relative_to(root)}")
    if mode == "prune-only":
        # The record is the audit trail of WHAT was pruned: write it even when
        # no tree was relinked, or the operator has no evidence of the deletion.
        result["bytes_after"] = _compact_bytes(runs_dir)
        _write_compaction_record(root, result)
        return result
    # 2. group the identical subtrees by their content digest
    groups = {}
    for run in sorted(runs_dir.iterdir()):
        if not run.is_dir():
            continue
        for sub in COMPACT_SUBTREES:
            d = run / sub
            if not d.is_dir():
                continue
            try:
                digest = _compact_tree_digest(d)
            except OSError as exc:
                result["errors"].append(f"{d}: {exc}")
                continue
            groups.setdefault(digest, []).append(d)
    result["groups"] = len(groups)
    for digest, paths in groups.items():
        if len(paths) < 2:
            continue
        src = paths[0]
        for dst in paths[1:]:
            tmp = dst.with_name(dst.name + ".compact-tmp")
            argv = _compact_cp(src, tmp, mode)
            cmd = " ".join(shlex.quote(a) for a in argv)
            result["commands"].append({"source": str(src.relative_to(root)),
                                       "target": str(dst.relative_to(root)),
                                       "command": cmd})
            print(f"[compact] {dst.relative_to(root)}: {cmd}")
            try:
                rmtree_force(tmp, ignore_errors=True)
                tmp.mkdir(parents=True, exist_ok=True)
                rc = subprocess.run(argv, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.PIPE)
                if rc.returncode != 0:
                    result["errors"].append(
                        f"{dst}: {cmd} -> rc={rc.returncode} {rc.stderr[:160]!r}")
                    rmtree_force(tmp, ignore_errors=True)
                    continue
                real = _compact_tree_digest(tmp)
                if real != digest:
                    result["errors"].append(f"{dst}: digest changed after copy")
                    rmtree_force(tmp, ignore_errors=True)
                    continue
                rmtree_force(dst, ignore_errors=True)
                os.replace(tmp, dst)
                result["relinked"] += 1
            except OSError as exc:
                result["errors"].append(f"{dst}: {exc}")
                rmtree_force(tmp, ignore_errors=True)
    result["bytes_after"] = _compact_bytes(runs_dir)
    _write_compaction_record(root, result)
    return result


def cmd_run_decide(args) -> bool:
    """`run`, then `decide`, in series, honouring decide's flags.

    Returns True only when the run phase completed every configured round (and,
    when it ran, the decide phase was reached); a partial/paused run returns
    False so the recovery report does not present it as a completed invocation.

    `run` holds the root lock for its whole phase and releases it when it
    returns; `decide` then takes the lock for its own writes (reports,
    decision.json, corpus_<root>/). The digest cache stays OFF for that
    phase: it rewrites files it hashed, and a same-size rewrite inside one
    timestamp tick would otherwise reuse the stale digest (main() left the cache
    off because `run-decide` is not a read-only command). A hard error inside
    `run` (a `die()`) propagates and the decide phase is skipped -- deciding a
    root that could not even be started would only repeat the same error.
    """
    _keep = getattr(args, "compact_keep_latest", None)
    if _keep is not None and int(_keep) < 0:
        die(f"--compact-keep-latest must be >= 0 (got {_keep})", code=2)
    _complete = cmd_run(args)
    if getattr(args, "_ran_quality_selection", False):
        return _complete
    _only = parse_only_spec(getattr(args, "only", None))
    if _only is not None and not _only.is_everything():
        # `--only` is a SESSION-SELECTION contract: the selected items run and
        # nothing else is started in that invocation. Deciding afterwards would
        # start a stage the selection did not name (and report its exit code).
        # `--only all` is exactly a plain run (cmd_run normalizes it away), so
        # it keeps the decide phase.
        print("[run-decide] --only selection: the decide phase is not started; run "
              "`decide` once the selected work is complete")
        return bool(_complete)
    if not _complete:
        # A manual run PAUSES after printing its prompts; the run phase returned
        # without an error, but no round is complete. Deciding now wrote a
        # decision.json/readme for bytes no panel ever judged.
        print("[run-decide] the run is not complete (manual pause or pending rounds): the decide "
              "phase is not started. Resume with `run` and decide once every round is done.")
        return False
    note = configure_hash_cache_for_command("decide", getattr(args, "root", None))
    if note:
        print(f"[run-decide] note: {note}")
    cmd_decide(args)
    # COMPACTION IS THE LAST STEP (2026-12-13). During the run a shared inode is
    # a corruption vector; after it, the identical sandbox trees can share
    # storage. The exact command is printed and logged so the operator can
    # reproduce or undo it.
    if getattr(args, "compact", "off") not in (None, "off"):
        try:
            _keep = getattr(args, "compact_keep_latest", None)
            rep = compact_runs(
                Path(args.root), mode=args.compact,
                keep_latest=None if _keep is None else int(_keep),
            )
            print(f"[compact] mode={rep.get('mode')} relinked={rep.get('relinked')} "
                  f"pruned={len(rep.get('pruned') or [])} "
                  f"errors={len(rep.get('errors') or [])} "
                  f"(reports/compaction.json)")
        except Exception as exc:                                      # noqa: BLE001
            print(f"[compact] skipped: {type(exc).__name__}: {exc}")
    return True
