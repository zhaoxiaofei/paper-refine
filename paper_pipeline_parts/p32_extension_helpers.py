# -*- coding: utf-8 -*-
# Part 32/33 of the pipeline -- executed by the loader, in order, in the
# loader's own module globals. Helper blocks moved here to keep every ordered
# implementation part under the 10,000-line ceiling.
from __future__ import annotations

# ---- _rewrite_view_references (moved from an earlier part) ----
def _rewrite_view_references(text: str, old_rel: str, new_rel: str, file_map: dict,
                             omitted=None) -> str:
    """Rewrite path-like references so the renamed tree stays buildable.

    Three passes: exact file paths/basenames anywhere; extension-less arguments
    of the LaTeX reference commands (never bare words in prose); and
    \\graphicspath entries (directory renames).

    `omitted` names source files the view will not carry. A reference command
    whose target is one of them is deleted rather than rewritten: the view must
    not point at a file it did not write (F01).
    """
    old_dir = posixpath.dirname(old_rel) or "."
    new_dir = posixpath.dirname(new_rel) or "."
    subs = {}
    stems = {}
    stems_source = {}
    stems_bib = {}
    stems_target = {}
    stems_sty = {}
    stems_cls = {}
    stems_bst = {}
    dir_map = {}
    # Ambiguity is PER TABLE: `plot` may be an ambiguous SOURCE stem (two
    # `plot.tex` in different directories) while the TARGET stem `plot` names
    # one image. A global set made the source clash suppress the valid
    # `\includegraphics{plot}` rewrite, leaving a dangling reference (R03).
    ambiguous = {}

    # An external URL is an identifier, not a package path: a local `data.csv`
    # rename must not rewrite `https://example.org/data.csv` (F16).
    _urls = []

    def _stash_url(m):
        _urls.append(m.group(0))
        return "\ue000%d\ue001" % (len(_urls) - 1)

    # Any URI scheme, not only http(s): an ftp/file URL's filename was rewritten
    # to an anonymous placeholder in the judge view.
    text = re.sub(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'<>]+", _stash_url, text)

    def add(mapping, old, new):
        amb = ambiguous.setdefault(id(mapping), set())
        if not old or old == new or old in amb:
            return
        if old in mapping and mapping[old] != new:
            # A bare basename that names TWO different package files cannot be
            # rewritten globally: the first insertion used to win and could point
            # at the wrong directory (F17). Keep the exact/relative mappings and
            # let the command-specific resolver decide.
            mapping.pop(old, None)
            amb.add(old)
            return
        mapping[old] = new

    for o, n in file_map.items():
        o_base, n_base = posixpath.basename(o), posixpath.basename(n)
        o_rel, n_rel = posixpath.relpath(o, old_dir), posixpath.relpath(n, new_dir)
        o_stem, n_stem = _latex_stem(o_rel), _latex_stem(n_rel)
        o_bstem, n_bstem = _latex_stem(o_base), _latex_stem(n_base)
        # The same source contributes a path-relative alias and a basename
        # alias. When both spellings are one key, the relative (destination-
        # aware) mapping is the one to keep: adding the basename form as a
        # second value made the file disagree with itself and marked the key
        # ambiguous, which suppressed a valid rewrite (R03).
        add(subs, o_rel, n_rel)
        if o_base != o_rel:
            add(subs, o_base, n_base)
        suffix = Path(o).suffix.lower()
        if suffix in VIEW_LATEX_TARGET_EXTS:
            # A target (`plot.pdf`) is what \includegraphics{plot} means.
            add(stems_target, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_target, o_bstem, n_bstem)
        if suffix in (VIEW_LATEX_TARGET_EXTS + VIEW_LATEX_SOURCE_EXTS):
            add(stems, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems, o_bstem, n_bstem)
        if suffix in VIEW_LATEX_SOURCE_EXTS:
            # `\input{fig1}` means the SOURCE `fig1.tex`, never the image
            # `fig1.png` that shares the stem; mixing both in one table let a
            # shuffled directory order rewrite the input to an image.
            add(stems_source, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_source, o_bstem, n_bstem)
        if suffix == ".bib":
            # A `.bib` has its own stem table: when main.tex and main.bib share
            # a stem, keeping both in one table cancelled the bibliography
            # rewrite and left \bibliography{main} dangling in the judge view
            # (F48).
            add(stems_bib, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_bib, o_bstem, n_bstem)
        if suffix == ".sty":
            add(stems_sty, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_sty, o_bstem, n_bstem)
        elif suffix == ".cls":
            add(stems_cls, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_cls, o_bstem, n_bstem)
        elif suffix == ".bst":
            add(stems_bst, o_stem, n_stem)
            if o_bstem != o_stem:
                add(stems_bst, o_bstem, n_bstem)
        o_dir, n_dir = posixpath.dirname(o), posixpath.dirname(n)
        if o_dir:
            add(dir_map, posixpath.relpath(o_dir, old_dir), posixpath.relpath(n_dir, new_dir))
    if subs:
        keys = sorted(subs, key=len, reverse=True)
        pat = re.compile(r"(?<![A-Za-z0-9_\\])(" + "|".join(re.escape(k) for k in keys)
                         + r")(?![A-Za-z0-9_])")
        text = pat.sub(lambda m: subs[m.group(1)], text)
    if stems or stems_bib or stems_sty or stems_cls or stems_bst or omitted:
        cmd_pat = re.compile(r"\\(?P<cmd>" + "|".join(LATEX_REF_CMDS)
                             + r")\b\*?(\s*\[[^\]]*\])?\s*\{([^{}]*)\}")

        def _ref_target_omitted(cmd, arg):
            """True when this command's target is a file the view omitted."""
            if not omitted:
                return False
            if cmd == "includegraphics":
                exts = VIEW_LATEX_TARGET_EXTS
            elif cmd == "usepackage":
                exts = (".sty",)
            elif cmd == "documentclass":
                exts = (".cls",)
            elif cmd == "bibliographystyle":
                exts = (".bst",)
            elif cmd in ("bibliography", "addbibresource"):
                exts = (".bib",)
            else:
                exts = (".tex", ".ltx")
            for cand in (arg, *(arg + ext for ext in exts)):
                resolved = (posixpath.normpath(posixpath.join(old_dir, cand))
                            if old_dir != "." else posixpath.normpath(cand))
                if resolved in omitted:
                    return True
            return False

        def _relative_input_target(arg):
            r"""The renamed path for an `\input` argument, by the file's OWN dir."""
            for cand in (arg, arg + ".tex", arg + ".ltx"):
                resolved = (posixpath.normpath(posixpath.join(old_dir, cand))
                            if old_dir != "." else posixpath.normpath(cand))
                if resolved in file_map:
                    target = file_map[resolved]
                    if not Path(arg).suffix:
                        target = _latex_stem(target)
                    return (posixpath.relpath(target, new_dir)
                            if new_dir != "." else target)
            return None

        def cmd_repl(m):
            arg = m.group(3)
            cmd = m.group("cmd")
            # \bibliography{refs,intro} and \addbibresource{refs,intro} carry
            # a comma-separated list; looking the whole string up left both
            # keys pointing at names the renamed tree no longer has.
            pieces = arg.split(",")
            if any(_ref_target_omitted(cmd, piece.strip()) for piece in pieces):
                # The target is not in the view, so any rewritten name would
                # dangle; drop the command instead (F01).
                return ""
            # \includegraphics{plot} means the PLOTTED file (`plot.pdf`), never
            # the standalone source (`plot.tex`) that happens to share its stem:
            # a source and a target of one stem must not compete for one key.
            if cmd == "includegraphics":
                table = stems_target
            elif cmd == "usepackage":
                table = stems_sty
            elif cmd == "documentclass":
                table = stems_cls
            elif cmd == "bibliographystyle":
                table = stems_bst
            elif cmd in ("bibliography", "addbibresource"):
                table = stems_bib or stems
            else:
                table = stems_source or stems
            mapped = [table.get(piece.strip(), piece) for piece in pieces]
            if mapped == pieces and cmd in ("input", "include", "subfile"):
                # The bare basename is ambiguous across directories; resolve
                # the argument against THE REFERRING FILE'S directory.
                mapped = []
                for piece in pieces:
                    resolved = _relative_input_target(piece.strip())
                    mapped.append(resolved if resolved else piece)
            if mapped == pieces:
                return m.group(0)
            return m.group(0).replace("{" + arg + "}", "{" + ",".join(mapped) + "}")

        # `\import{dir/}{file}` and `\subimport{dir/}{file}` name ONE input in
        # two arguments; rewriting either alone leaves a broken path (F14).
        def import_repl(m):
            cmd, arg_dir, arg_file = m.group("cmd"), m.group(3), m.group(4)
            combined = posixpath.normpath(arg_dir + arg_file)
            if _ref_target_omitted("import", combined):
                # The imported file is not in the view; a rewritten argument
                # would dangle (F01).
                return ""
            for o, n in file_map.items():
                if _latex_stem(o) == combined:
                    stem = _latex_stem(n)
                    new_sub = posixpath.dirname(stem)
                    return ("\\" + cmd + "{" + (new_sub + "/" if new_sub else "")
                            + "}{" + posixpath.basename(stem) + "}")
            return m.group(0)

        text = re.sub(r"\\(?P<cmd>import|subimport)\b\*?(\s*\[[^\]]*\])?\s*"
                      r"\{([^{}]*)\}\s*\{([^{}]*)\}",
                      import_repl, text)
        text = cmd_pat.sub(cmd_repl, text)

    # A renamed Python module keeps its import graph only if the import site is
    # rewritten too: `helper.py` -> `f2.py` left `import helper` broken (F15).
    # A renamed PACKAGE is the harder case: the anonymous layout flattens and
    # renames every directory, so `helper/__init__.py` may become `d01/f0002.py`
    # and `helper/sub.py` `d01/f0003.py`.  `import helper.sub` named neither new
    # file and was left behind, leaving the code unrunnable (F-016).  The view
    # therefore rewrites the WHOLE import graph onto the anonymous module paths
    # and re-binds the original names as aliases: `pkg` is bound to the renamed
    # `__init__` module and `pkg.sub` to the renamed module, so the rewritten
    # code keeps the same bindings it had before the rename.
    if Path(old_rel).suffix.lower() == ".py":
        def _py_dotted(rel: str) -> str:
            """Dotted MODULE name of a package-relative `.py` path."""
            parts = list(Path(rel).with_suffix("").parts)
            if parts and parts[-1] == "__init__":
                parts = parts[:-1]
            return ".".join(parts)

        _py_mods = {}
        for o, n in file_map.items():
            if Path(o).suffix.lower() == ".py":
                _old_mod = _py_dotted(o)
                if _old_mod:
                    _py_mods[_old_mod] = _py_dotted(n)

        _cur_mod = _py_dotted(old_rel)
        _cur_pkg = (_cur_mod.split(".") if Path(old_rel).name == "__init__.py"
                    else _cur_mod.split(".")[:-1])

        def _py_sibling(name: str):
            """The renamed BASENAME of a module beside the current file.

            All files of one original directory share one anonymous directory
            (`_view_layout`), so a script in a renamed subdirectory still runs
            with its own directory on `sys.path` and an absolute `import
            helper` must name the renamed `fNNNN.py` beside it. The full dotted
            map alone left that pre-F-016 layout broken (R01).
            """
            if not _cur_pkg or "." in name:
                return None
            sibling = ".".join(_cur_pkg + [name])
            if sibling == _cur_mod:
                return None
            mapped = _py_mods.get(sibling)
            return mapped.rsplit(".", 1)[-1] if mapped else None
        _alias_n = [0]

        def _tmp_name():
            _alias_n[0] += 1
            return f"_vmod{_alias_n[0]}"

        def _resolve_relative(level, module):
            """Original dotted target for a `from .…module import …`."""
            if not _cur_pkg or level < 1 or level > len(_cur_pkg):
                return None
            base = _cur_pkg[:len(_cur_pkg) - (level - 1)]
            if module:
                base = base + module.split(".")
            return ".".join(base)

        def _prefix_imports(name):
            """`import` every mapped package prefix of `name` (side effects)."""
            out = []
            parts = name.split(".")
            for i in range(1, len(parts)):
                pre = ".".join(parts[:i])
                if pre in _py_mods and pre != _cur_mod:
                    out.append(f"import {_py_mods[pre]}")
            return out

        def _import_alias(al, top_level):
            """(statements, changed) for one `import n [as x]` alias."""
            n = al.name
            original = f"import {n}" + (f" as {al.asname}" if al.asname else "")
            mapped = _py_mods.get(n)
            if mapped is None:
                mapped = _py_sibling(n)
            if mapped is None:
                return [original], False
            if al.asname:
                return (_prefix_imports(n)
                        + [f"import {mapped} as {al.asname}"]), True
            root = n.split(".")[0]
            if root not in _py_mods:
                if "." in n:
                    # A namespace-package root has no `__init__.py` to map; import
                    # the renamed module itself and keep going where possible.
                    return _prefix_imports(n) + [f"import {_py_mods[n]}"], True
                # A module BESIDE this script: the renamed file's basename is
                # importable from the script's own directory.
                if top_level:
                    return [f"import {mapped}", f"{n} = {mapped}"], True
                return [f"import {mapped} as {n}"], True
            if "." not in n:
                if top_level:
                    # The documented top-level form (`import f2` + binding),
                    # which keeps `helper` usable after the rename.
                    return [f"import {_py_mods[n]}", f"{n} = {_py_mods[n]}"], True
                return [f"import {_py_mods[n]} as {n}"], True
            # `import a.b.c` binds `a`; import each renamed prefix and attach
            # `b`/`c` to it so `a.b.c` still resolves.
            out = [f"import {_py_mods[root]} as {root}"]
            for i in range(2, len(n.split(".")) + 1):
                pre = ".".join(n.split(".")[:i])
                if pre not in _py_mods:
                    break
                temp = _tmp_name()
                out.append(f"import {_py_mods[pre]} as {temp}")
                out.append(f"{pre} = {temp}")
            return out, True

        def _from_stmts(node, base_orig):
            """Statements for a `from base import …`, or None when unmapped."""
            if not base_orig:
                return None
            mapped = _py_mods.get(base_orig) or _py_sibling(base_orig)
            if not mapped:
                return None
            out, attrs, changed = [], [], False
            for al in node.names:
                if al.name == "*":
                    out.append(f"from {mapped} import *")
                    changed = True
                    continue
                sub = f"{base_orig}.{al.name}"
                if sub in _py_mods:
                    out += _prefix_imports(sub)
                    out.append(f"import {_py_mods[sub]} as {al.asname or al.name}")
                    changed = True
                else:
                    attrs.append(al.name
                                 + (f" as {al.asname}" if al.asname else ""))
            if attrs:
                out.append(f"from {mapped} import "
                           + ", ".join(attrs))
                changed = True
            return out if changed else None

        def _rewrite_python_imports(source: str):
            """Rewrite IMPORT STATEMENTS via the AST, preserving every binding.

            The old line-anchored regex saw only the first name of an
            `import a, b` statement, missed `if True: import helper`, and — worse
            — matched a line inside a triple-quoted STRING, editing program data
            rather than code. An AST only reports real import nodes; a source
            that does not parse is left byte-identical (a judge view must not
            gain a semantic edit from the anonymizer's own guess).
            """
            try:
                tree = ast.parse(source)
            except (SyntaxError, ValueError):
                return None
            starts = [0]
            for _line in source.splitlines(keepends=True):
                starts.append(starts[-1] + len(_line))

            def _pos(lineno, col):
                # `ast` reports col_offset in UTF-8 BYTES; `source` is a str,
                # so a non-ASCII character before the import shifted the span
                # and the cut landed inside the keyword (`iimport`) (F-016).
                line = source.splitlines(keepends=True)[lineno - 1]
                prefix = line.encode("utf-8")[:max(0, int(col))]
                return starts[lineno - 1] + len(prefix.decode("utf-8", "ignore"))

            edits = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    stmts, changed = [], False
                    for al in node.names:
                        part, one = _import_alias(
                            al, node.col_offset == 0 and len(node.names) == 1)
                        stmts += part
                        changed = changed or one
                    if changed:
                        edits.append((node, stmts))
                elif isinstance(node, ast.ImportFrom):
                    base = (_resolve_relative(node.level, node.module)
                            if node.level else node.module)
                    stmts = _from_stmts(node, base)
                    if stmts:
                        edits.append((node, stmts))
            if not edits:
                return source
            spans = []
            for node, stmts in edits:
                # At column 0 the replacement can use real lines; an inline or
                # indented import statement must stay ONE line (`;`), or the
                # generated statement escapes if/for/try blocks.
                sep = "\n" if node.col_offset == 0 else "; "
                spans.append((_pos(node.lineno, node.col_offset),
                              _pos(node.end_lineno, node.end_col_offset),
                              sep.join(stmts)))
            spans.sort()
            out, last = [], 0
            for start, end, replacement in spans:
                if start < last:            # overlapping node (should not happen)
                    continue
                out.append(source[last:start])
                out.append(replacement)
                last = end
            out.append(source[last:])
            return "".join(out)

        _py_rewritten = _rewrite_python_imports(text)
        if _py_rewritten is not None:
            text = _py_rewritten
    if dir_map:
        def one(mm):
            d = mm.group(1).rstrip("/")
            d = re.sub(r"^\./", "", d)       # `./figures` and `figures` are one key
            return "{" + (dir_map.get(d, d) or ".") + "/}"

        # `\graphicspath{{figures/}}` has TWO brace levels. The old non-greedy
        # regex stopped at the first `}`, so group(1) was "{figures/" and the
        # inner `{dir}` substitution never matched: the directory rename was
        # dead code and a judge view kept pointing at the old figure directory.
        # Scan the argument's balanced braces instead.
        out, pos = [], 0
        for m in re.finditer(r"\\graphicspath\s*\{", text):
            if m.start() < pos:
                continue
            depth, j = 1, m.end()
            while j < len(text) and depth:
                if text[j] == "{":
                    depth += 1
                elif text[j] == "}":
                    depth -= 1
                j += 1
            if depth:                  # unclosed argument: leave it untouched
                break
            out.append(text[pos:m.start()])
            out.append("\\graphicspath{")
            out.append(re.sub(r"\{([^{}]*)\}", one, text[m.end():j - 1]))
            out.append("}")
            pos = j
        out.append(text[pos:])
        text = "".join(out)
    for _i, _url in enumerate(_urls):
        text = text.replace("\ue000%d\ue001" % _i, _url)
    return text


# ---- strip_non_shippable_files_in_dir (moved from an earlier part) ----
def strip_non_shippable_files_in_dir(dirp: Path) -> dict:
    """Delete `is_non_shippable_name` files below `dirp`; return what went.

    The stage-side sweep before a package's corpus identity is recorded (and
    the last-resort helper for a package built by an older orchestrator; a
    publication that meets such a package preserves the pin and reports the
    residue instead of changing judged bytes). Files inside an EVIDENCE area
    are never touched -- that
    subtree is read-only by contract (`raw-data/` is a byte-frozen input). A
    `__pycache__/` directory emptied by removing its bytecode files is removed
    too (bottom-up): an empty directory is still a directory the next round
    would carry, and leaving it contradicts this sweep's own contract (F082).

    Returns `{"removed": [rel, ...], "kept_in_evidence": [rel, ...],
    "failed": [{path, error}, ...]}`. A non-empty `failed` list RAISES after
    the sweep: a junk file still in the tree must never be reported as gone,
    because the caller then records the corpus digest and a clean sweep while
    the file ships (F145).
    """
    out = {"removed": [], "kept_in_evidence": [], "failed": []}
    dirp = Path(dirp)
    if dirp.is_symlink():
        # `rglob` would descend through a root link and `unlink()` the target's
        # files. A package root is a real directory; a link is a different tree
        # and is never this function's to delete.
        out["skipped_symlink"] = str(dirp)
        return out
    if not dirp.is_dir():
        return out
    _walk_gaps = []
    _walk_files = sorted(_iter_tree_files(dirp, gaps=_walk_gaps))
    for _gap in _walk_gaps:
        out["failed"].append({
            "path": str(_gap),
            "error": "unreadable directory: the non-shippable sweep could not "
                     "certify a clean package"})
    for q in _walk_files:
        if not q.is_file() or not is_non_shippable_name(q.name):
            continue
        rel = q.relative_to(dirp).as_posix()
        if is_evidence_rel(rel):
            out["kept_in_evidence"].append(rel)
            continue
        try:
            q.unlink()
        except FileNotFoundError:
            pass                          # already gone: nothing left to ship
        except OSError as e:
            # Never `continue` silently: the path would be in neither list, and
            # the stage would certify a sweep that left the junk in place.
            out["failed"].append({"path": rel, "error": f"{type(e).__name__}: {e}"})
            continue
        out["removed"].append(rel)
    # A __pycache__ directory this sweep emptied is residue with no content:
    # remove it bottom-up so the delivered/corpus tree does not carry the empty
    # directory the docstring promises to avoid (F082).
    _cache_dirs = []
    for _cr, _cdirs, _cfiles in os.walk(dirp, onerror=lambda _e: None):
        for _d in _cdirs:
            _cp = Path(_cr) / _d
            if _cp.name == "__pycache__" and _cp.is_dir() and not _cp.is_symlink():
                _cache_dirs.append(_cp)
    for cache in sorted(_cache_dirs,
                        key=lambda p: len(p.parts), reverse=True):
        # The directory sweep honours the same evidence-area guard as the file
        # loop: a cache directory below `raw-data/` (or another evidence area)
        # is part of a byte-frozen input and is never removed (R05).
        if is_evidence_rel(cache.relative_to(dirp).as_posix()):
            continue
        try:
            if not any(cache.iterdir()):
                cache.rmdir()
        except OSError:
            continue
    if out["failed"]:
        err = OSError(
            "the non-shippable-file sweep could not remove "
            + ", ".join(f"{f['path']} ({f['error']})" for f in out["failed"])
            + "; the package still carries file(s) no submission may ship")
        # Carry the removals that DID happen: the caller's failure record must
        # not report an empty `removed` list (F100).
        err.partial = out
        raise err
    return out


# ---- structured_output_files (moved from an earlier part) ----
def structured_output_files(sb: Path, rec: dict, gaps: list = None) -> list:
    """(rel, path) of every JSON/XML/DOCX file the run was supposed to WRITE.

    Difference-tracking auxiliaries (see TRACKING_AUX_NAME_RE) are skipped: they
    are not submission content anywhere in this pipeline (see AUX_FILES_RULE), so a
    tracked-changes writer that degrades or emits a marker file must not fail the
    run. The pipeline's own tracked-changes copies are produced independently under
    <root>/redlines/ and <root>/tracking/.
    """
    kind = rec.get("kind")
    out, seen = [], set()
    for _rel in STRUCTURED_OUTPUT_JSON.get(kind, ()):
        rel = _rel
        if (kind == "revision_repair"
                and (sb / REPAIR_POST_DIR).is_dir()
                and not (sb / REVISED_DIR).is_dir()
                and str(rel).startswith(REVISED_DIR + "/")):
            rel = REPAIR_POST_DIR + str(rel)[len(REVISED_DIR):]
        p = sb / rel
        if p.is_file() and rel not in seen:
            seen.add(rel)
            out.append((rel, p))
    for root_rel in STRUCTURED_OUTPUT_ROOTS.get(kind, ()):
        d = sb / root_rel
        if not d.is_dir():
            continue
        for p in sorted(_iter_tree_files(d, gaps=gaps)):
            if not p.is_file() or _is_aux_doc(p.name) \
                    or p.suffix.lower() not in (".json", ".xml", ".docx"):
                continue
            rel = p.relative_to(sb).as_posix()
            if "work" in Path(rel).parts:
                # Scratch, never a deliverable. A judge reorganizes the blinded
                # views into `judge_review/work/` (normalized copies, renders,
                # sweeps) and one of those intermediate .docx can be truncated
                # mid-write without saying anything about the panel: the 2026-09-23
                # round-1 panel failed two sessions on
                # `judge_review/work/norm_*/f000N.docx is malformed DOCX` even
                # though their scores.json and their frozen views were intact.
                continue
            if rel not in seen:
                seen.add(rel)
                out.append((rel, p))
    return out




def clear_stale_completed_round_incomplete_detail(ctx) -> list:
    """Drop stale terminal `incomplete_detail` from already-completed rounds (R02).

    `finalize_round`/`drive_round` clear the field when a round finishes, but a
    historical root finalized by older code can still carry the old terminal
    detail on a `status: done` round. Normalize those records on sync-code/decide
    and keep the `reports/round<r>.json` snapshot consistent with state.json.
    """
    state = getattr(ctx, "state", None)
    rounds = state.get("rounds") if isinstance(state, dict) else None
    if not isinstance(rounds, dict):
        return []
    cleared = []
    reports_dir = getattr(ctx, "reports_dir", None)
    for key, rec in list(rounds.items()):
        if not isinstance(rec, dict) or rec.get("status") != "done":
            continue
        changed = False
        if "incomplete_detail" in rec:
            rec.pop("incomplete_detail", None)
            changed = True
        try:
            rno = int(rec.get("round", key))
        except (TypeError, ValueError, OverflowError):
            rno = None
        if rno is not None and reports_dir is not None:
            rp = Path(reports_dir) / f"round{rno}.json"
            if rp.is_file():
                data = read_json(rp, revive=False, lenient=True)
                if isinstance(data, dict):
                    rr = data.get("round_record")
                    if isinstance(rr, dict) and "incomplete_detail" in rr:
                        rr.pop("incomplete_detail", None)
                        write_json_atomic(rp, data)
                        changed = True
        if changed:
            cleared.append(str(key))
    return cleared


def reset_stale_blocked_champion_audits(ctx, sync_stamp):
    """Reset champion-audit records made by an older code bundle (F04)."""
    _new_code = ""
    try:
        _new_code = champion_code_digest() if "champion_code_digest" in globals() else ""
    except Exception:                                             # noqa: BLE001
        _new_code = ""
    _reopened = []
    for _rid, _rec in (ctx.state.get("runs") or {}).items():
        if not isinstance(_rec, dict):
            continue
        if _rec.get("kind") != CHAMPION_AUDIT_KIND:
            continue
        if not (_rec.get("blocked_author_work")
                or _rec.get("status") == "failed"):
            continue
        if _rec.get("pipeline_code_digest") == _new_code and _new_code:
            continue
        _hist = (_rec.get("attempts_log")
                 if isinstance(_rec.get("attempts_log"), list) else [])
        if not _rec.get("attempts") and _hist:
            _rec["attempts"] = len(_hist)
        if not _rec.get("stage_attempts") and _hist:
            _rec["stage_attempts"] = len(_hist)
        _done = 0
        try:
            _done = int(_rec.get("attempts_done") or 0)
        except (TypeError, ValueError, OverflowError):
            _done = 0
        _seen = len(_hist)
        for _entry in _hist:
            if not isinstance(_entry, dict):
                continue
            try:
                _n = int(_entry.get("attempt") or 0)
            except (TypeError, ValueError, OverflowError):
                continue
            if _n > _seen:
                _seen = _n
        if _seen > _done:
            _rec["attempts_done"] = _seen
        if not _rec.get("started"):
            _moved = next((str(e.get("moved_at") or "") for e in _hist
                           if isinstance(e, dict) and e.get("moved_at")), "")
            _rec["started"] = _rec.get("created") or _moved or None
        if _rec.get("last_duration") is None:
            _wq = (_rec.get("write_quality")
                   if isinstance(_rec.get("write_quality"), dict) else {})
            _durs = [float(s.get("duration") or 0.0)
                     for s in (_wq.get("sessions") or [])
                     if isinstance(s, dict)]
            if _durs:
                _rec["last_duration"] = round(sum(_durs), 1)
        _rec["status"] = "failed"
        for _k in ("blocked_author_work", "blocked_author_kind",
                   "author_work_advisory",
                   "champion_audit_result", "champion_post_champion",
                   "champion_post_changed", "champion_post_run",
                   "champion_post_digest", "champion_withheld",
                   "write_quality", "last_error", "postcheck", "finished"):
            _rec.pop(_k, None)
        _rec["stale_terminal_reset_at"] = sync_stamp
        _rec["stale_terminal_reset_code"] = _new_code
        _reopened.append(str(_rid))
    if _reopened:
        ctx.log("sync-code-reset-blocked-champion", detail=", ".join(_reopened))
    return _reopened

def write_quality_ctx(sb):
    """Best-effort Ctx for a writer sandbox under a pipeline root (F06/R04)."""
    try:
        for root in Path(sb).resolve().parents:
            if not ((root / "state.json").is_file()
                    or (root / "pipeline_config.json").is_file()):
                continue
            ctx = Ctx(root)
            ctx.load(read_only=True)
            return ctx
        return None
    except (Exception, SystemExit):                               # noqa: BLE001
        return None

# ---- package display / publication helpers (moved from p12 to keep it under the 10,000-line ceiling) ----

def _mcb_row_is_header(cells: list) -> bool:
    """True for a table header row (so it is not reported as an unparsable row)."""
    tokens = {"method", "metric", "dataset", "label", "cap", "cncap", "n", "p",
              "r", "ci", "q1", "q3", "mean", "median", "value", "rank",
              "rankposition", "confidenceinterval", "percent"}
    hits = 0
    for c in cells or []:
        t = re.sub(r"\\[A-Za-z]+", "", str(c or "").lower())
        t = re.sub(r"[^a-z0-9]+", "", t)
        if not t:
            continue
        if t in tokens or t.startswith("cncap") or t.endswith("ci") \
                or "confidenceinterval" in t:
            hits += 1
    return hits >= max(2, len(cells or []) // 2)


def _md_table_captions(lines: list, header_idx: int, table_end_idx: int) -> list:
    """Caption/rule candidates above or below a Markdown table (F19/R03)."""
    cap = re.compile(r"(?i)^(?:table|figure|fig\.?)\s*\d")
    def block(k, step):
        out = []
        while 0 <= k < len(lines):
            s = lines[k].strip()
            if not s or s.startswith("#") or "|" in s:
                break
            out.append(s)
            k += step
        return out
    cap_of = lambda blk: " ".join(
        blk[next((j for j, x in enumerate(blk) if cap.match(x)), len(blk)):])
    def near(k, step):
        while 0 <= k < len(lines):
            s = lines[k].strip()
            if s.startswith("#") or "|" in s:
                return ""
            if s and cap.match(s):
                return " ".join(block(k, 1))
            k += step
        return ""
    i = header_idx - 1
    while i >= 0 and not lines[i].strip(): i -= 1
    above = block(i, -1)[::-1]
    j = table_end_idx
    while j < len(lines) and not lines[j].strip(): j += 1
    below = block(j, 1)
    cand = [cap_of(above), near(header_idx - 1, -1), near(table_end_idx, 1),
            cap_of(below), " ".join(above), " ".join(below)]
    return [c for n, c in enumerate(cand) if c and c not in cand[:n]]


def _remap_published_document_roles(ctx: Ctx, counter: dict) -> dict:
    """Remap carried declared-document paths through the publication counter.

    The generation counter renames the package files after the pin check, so a
    `documents` role map carried into `paper-refine.config.json` must follow
    those renames (token-free declarations map to their token-free new name).
    The in-memory role registry is rebuilt from the remapped declarations so
    the rest of this decision measures the documents under their new names.
    """
    docs = (getattr(ctx, "cfg", None) or {}).get("documents")
    file_map = (counter or {}).get("file_map") or {}
    if not docs or not file_map:
        return {"changed": False, "count": 0}
    by_tf = {}
    for old, new in file_map.items():
        key = document_path_without_token(old)
        if key and key not in by_tf:
            by_tf[key] = (str(old), str(new))

    def _map_path(path):
        text = str(path or "").replace("\\", "/").strip()
        if not text:
            return path
        if text in file_map:
            return file_map[text]
        key = document_path_without_token(text)
        ent = by_tf.get(key)
        if ent is None:
            base = Path(key).name
            matches = [pair for k, pair in by_tf.items() if Path(k).name == base]
            if len(matches) == 1:
                ent = matches[0]
            elif len(matches) > 1:
                return path      # ambiguous basename: leave the declaration unchanged (F38)
        if ent is None:
            return path
        old, new = ent
        if DOC_TOKEN_RE.search(Path(text).stem):
            return new
        return document_path_without_token(new)

    def _remap_docs(value):
        if isinstance(value, dict):
            out = dict(value)
            items = out.get("items")
            if isinstance(items, list):
                new_items = []
                for item in items:
                    if isinstance(item, dict) and "path" in item:
                        item = dict(item)
                        item["path"] = _map_path(item["path"])
                    new_items.append(item)
                out["items"] = new_items
            return out
        if isinstance(value, list):
            new_list = []
            for item in value:
                if isinstance(item, dict) and "path" in item:
                    item = dict(item)
                    item["path"] = _map_path(item["path"])
                new_list.append(item)
            return new_list
        return value

    remapped = _remap_docs(docs)
    changed = remapped != docs
    ctx.cfg["documents"] = remapped
    if isinstance(getattr(ctx, "state", None), dict):
        scfg = ctx.state.get("config")
        if isinstance(scfg, dict) and "documents" in scfg:
            scfg["documents"] = remapped
    report = configure_document_roles(remapped)
    return {"changed": changed, "count": int(report.get("count") or 0),
            "installed": bool(report.get("installed"))}


def decision_champion_row(agg: dict, stored: dict) -> dict:
    """The statistics row of the round's JUDGED candidate.

    `stats_row_for` is keyed on the candidate id, but a deduplicated fresh
    champion is stored as the representative id (`champion_rep`); looking up
    only `champion` lost the panel statistics (F086). When the post-repair
    candidate `cr` won, its stats live in `stored["post_repair"]["aggregate"]`,
    so merge that row into the lookup aggregate first.
    """
    stored = stored if isinstance(stored, dict) else {}
    return stats_row_for(
        merge_post_repair_agg(agg, stored),
        stored.get("champion_rep") or stored.get("champion")) or {}


