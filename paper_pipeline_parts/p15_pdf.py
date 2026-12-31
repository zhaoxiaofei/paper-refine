# -*- coding: utf-8 -*-
# Part 15/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

# =====================================================================
# PERSISTENT PDF RENDERS (LaTeX compile + DOCX conversion)
#
# At each round close the version packages are COMPILED/CONVERTED, not just
# diffed: every LaTeX root (`\documentclass`) is built with
# `latexmk -pdf -interaction=nonstopmode -halt-on-error` inside a disposable
# copy, and every `.docx` is converted through the documented renderer chain
# (the docx-converter MCP tool first, then docx2pdf.sh, then LibreOffice). The
# PDFs are stored under <root>/pdfs/ (prune never touches them), so they outlive
# the whole `paper_refine_pipeline.py` run. A compile/conversion failure is a WARNING:
# it is recorded in the manifest and printed, and it never fails a stage, a
# round or a decision. The pass starts no agent session.
# =====================================================================

PDF_DIRNAME = "pdfs"
PDF_MANIFEST = "manifest.json"
LATEX_COMPILE_TIMEOUT = 900
PDF_CONVERT_TIMEOUT = 900
# A tracking PDF larger than this is a candidate for Ghostscript deduplication.
# pdfTeX copies an included page's WHOLE shared /XObject dictionary for every
# `\includegraphics[page=N]`; a matplotlib figure PDF with one shared resource
# dict became 391 MB of 22 copies of the same 18 MB of images on the
# `cnb-to35` 2026-11-29 run. The clean persistent renders are already
# distilled; tracking builds were not. The threshold keeps ordinary small
# tracking PDFs byte-identical and pays the gs cost only for the pathological
# case.
TRACKING_PDF_DISTILL_MIN_BYTES = 32 * 1024 * 1024
# A backstop for a tracking render the distillation could not shrink (gs
# missing, a gs refusal, an exotic document): it is AUXILIARY and must never be
# shipped, so a file at/over this size is named in the tracking row.
TRACKING_PDF_HARD_MAX_BYTES = 128 * 1024 * 1024
PDF_DISTILL_TIMEOUT = 900
# A distilled render may re-encode fonts and re-flow one hyphenated token
# (`autoinferred` -> `autocalls` at a line break in the 2026-12-01 run), so the
# extractable text is compared as a TOKEN MULTISET, not a byte digest: a real
# content loss (a dropped page, figure caption or table row) moves this far
# below the floor, while extraction noise stays at ~0.9999. Below the floor the
# original is kept (fail closed).
PDF_TEXT_SIMILARITY_MIN = 0.9995

# TeX non-compiled regions (comments, verbatim/*/listing/minted environments,
# inline \verb/\lstinline/\mintinline and \endinput) come from the ONE shared
# source parser in manuscript_words (F10/F46); p15 must not keep a drifted copy.


def _strip_tex_if_false(text: str) -> str:
    """Remove `\\iffalse ... \\fi` dead branches (nested `\\if...` aware).

    A `\\documentclass` inside a disabled branch is not a compile root: treating
    it as one produced a spurious failed PDF row (F41).
    """
    out, pos, depth, live_from = [], 0, 0, None
    for m in re.finditer(r"\\(iffalse|if[a-zA-Z@]*|fi|else)(?![A-Za-z@])", text):
        tok = m.group(1)
        if depth == 0:
            if tok == "iffalse":
                out.append(text[pos:m.start()])
                pos = m.start()
                depth = 1
                live_from = None
            continue
        if tok == "fi":
            depth -= 1
            if depth == 0:
                if live_from is not None:
                    # \iffalse ... \else THIS ... \fi: the else branch is
                    # LIVE and was previously deleted with the dead prefix.
                    out.append(text[live_from:m.start()])
                pos = m.end()
                live_from = None
        elif depth == 1 and tok == "else":
            # Drop the dead pre-else branch, keep everything after \else.
            if live_from is None:
                live_from = m.end()
        elif tok.startswith("if"):
            depth += 1
    if depth:
        # An unterminated false branch runs to EOF. If its live \else branch
        # was reached, keep that branch; only the dead prefix is dropped.
        if live_from is not None:
            out.append(text[live_from:])
        return "".join(out)
    out.append(text[pos:])
    return "".join(out)


def tex_visible_has_documentclass(text: str) -> bool:
    """True when COMPILED LaTeX source declares \\documentclass.

    Comments, verbatim/lstlisting/minted environments, inline \\verb and
    \\iffalse branches are not compiled source; a raw search treated a
    commented-out documentclass fragment as a standalone root.
    """
    _visible = _word_rules.latex_source_text(text or "")
    _visible = _strip_tex_if_false(_visible)
    return bool(re.search(r"\\documentclass\b", _visible))


def latex_root_documents(dirp: Path, gaps: list = None) -> list:
    """Relative paths of the `.tex`/`.ltx` files that are a COMPILE ROOT.

    A root carries `\\documentclass`; a fragment that is only `\\input`-ed by
    the root is not compiled on its own (it would fail without the preamble),
    and neither is an auxiliary or a `work/` scratch file.

    `gaps` (optional) receives one line per `.tex` that could not be examined:
    the read is bounded, so a runaway package file cannot make `decide` load a
    multi-gigabyte document whole, and the caller records what it skipped.
    """
    out = []
    if not dirp.is_dir():
        return out
    for p in sorted(_iter_tree_files(dirp, gaps=gaps)):
        # A symlinked .tex is not package content: `is_file()` followed it and
        # the outside file's text reached the persistent PDF (the 2026-10-28
        # audit's F26).
        if p.is_symlink() or not p.is_file() or p.suffix.lower() not in (".tex", ".ltx"):
            continue
        rel = p.relative_to(dirp)
        if p.name.startswith("~$") or _is_aux_doc(p.name) \
                or any(part == "work" for part in rel.parts[:-1]) \
                or is_evidence_rel(rel.as_posix()):
            continue
        # BOUNDED: this runs at `decide` time on agent-written packages, and a
        # 10 GiB `.tex` must not be loaded whole (the same rule every other
        # package read follows). `read_text_bounded` also refuses a symlink/FIFO
        # swapped in after the walk.
        head = read_text_bounded(p)
        if head is None:
            if gaps is not None:
                gaps.append(f"{rel.as_posix()}: over the byte budget or unreadable; "
                            f"its `\\documentclass` was NOT examined")
            continue
        # Comments and verbatim bodies are not compiled source; a
        # `% \documentclass` or a sample inside verbatim is not a root (F74).
        # Comments MUST be stripped FIRST: a commented-out `\begin{verbatim}`
        # otherwise paired with a later commented `\end{verbatim}` and blanked
        # a real `\documentclass` between them, so a real root was never
        # detected or compiled (F061).
        # Every non-compiled region counts: the comment/lstlisting/minted
        # environments and inline \verb/\lstinline too, or a fragment whose
        # only `\documentclass` sits in one is compiled standalone (R08).
        if tex_visible_has_documentclass(head):
            out.append(rel.as_posix())
    return out


def _enclosing_pipeline_root(path: Path):
    """Nearest ancestor carrying a pipeline root's markers, or None."""
    try:
        cur = Path(path).resolve()
    except (OSError, RuntimeError):
        return None
    for candidate in (cur, *cur.parents):
        if ((candidate / "pipeline_config.json").is_file()
                or (candidate / "state.json").is_file()):
            return candidate
    return None


def _canonical_evidence_entry(link: Path, owner_root: Path) -> bool:
    """True only for the owner root's `<root>/<pristine>/<area>` link.

    `PRISTINE_RESOLVE_DIRNAMES` includes the pre-2026-12-10 spelling: a root
    created before the rename keeps `non_revised/`, and its canonical evidence
    links must not be mistaken for hostile package symlinks.
    """
    if owner_root is None:
        return False
    try:
        target = Path(link).resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    # Equality with `<root>/non-revised/<area>` is not enough: that canonical
    # path can itself be a symlink to an outside directory (F01). The evidence
    # store is inside the owner root by construction, exactly like
    # `is_canonical_evidence_link`, so a target outside it is refused.
    if not is_within(target, Path(owner_root)):
        return False
    if not target.is_dir() or target.name != Path(link).name:
        return False
    for dirname in PRISTINE_RESOLVE_DIRNAMES:
        try:
            canonical = (Path(owner_root) / dirname / Path(link).name).resolve(strict=True)
        except (OSError, RuntimeError):
            continue
        if target == canonical:
            return True
    return False


def _package_symlink_problems(pkg: Path) -> list:
    """Relative paths of package entries that are symlinks (evidence excepted).

    `shutil.copytree(..., symlinks=False)` follows a nested link, so a package
    could pull an outside TeX source (and its text) into the compiled PDF. The
    read-only evidence areas are legitimately linked and are excluded from the
    build copy, so they are not reported.
    """
    out = []
    pkg = Path(pkg)
    owner_root = _enclosing_pipeline_root(pkg)
    for p in sorted(pkg.rglob("*")):
        if not p.is_symlink():
            continue
        rel = p.relative_to(pkg)
        if rel.parts and rel.parts[0] in EVIDENCE_DIRNAMES:
            # Only the OWNER root's canonical store may be followed. A planted
            # `raw-data -> /outside` used to be exempted by NAME, and the LaTeX
            # build then embedded outside content in the published PDF (F49).
            # A NESTED link inside an evidence area is not a package link: the
            # no-follow evidence copy skips and records it (F098), so it must
            # not turn the whole compile into a refusal.
            if len(rel.parts) > 1:
                continue
            if _canonical_evidence_entry(p, owner_root):
                continue
            out.append(rel.as_posix())
            continue
        if p.name.startswith("~$") or any(part == "work" for part in rel.parts[:-1]):
            continue
        out.append(rel.as_posix())
    return out


def _copy_evidence_no_follow(src_dir: Path, dst_dir: Path) -> list:
    """Copy one evidence area WITHOUT following its nested symlinks.

    The `symlinks=False` fallback used when a platform cannot create the
    evidence-area link FOLLOWED every nested link inside `raw-data/` or the
    feedback area, copying outside content into the LaTeX build tree and then
    into the compiled PDF -- the package's own symlink refusal, which exempts
    the evidence areas, was thus evaded. A nested link has no place in a build
    tree the compiler reads, so it is SKIPPED and named in the returned list.
    """
    skipped = []

    def _ignore(dirpath, names):
        out = []
        for name in names:
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                skipped.append(Path(full).relative_to(src_dir).as_posix())
                out.append(name)
        return out

    # An evidence area is READ-ONLY by contract, and a reused build tree can
    # still carry the previous copy's modes: `copytree(dirs_exist_ok=True)`
    # would raise EACCES on the first 0444 file (and could not create a missing
    # subdirectory under a 0555 parent). Clear the write bits on the tree the
    # PIPELINE owns; `copytree` re-applies the SOURCE's modes via `copystat` as
    # it goes, so the copied evidence ends read-only again.
    if Path(dst_dir).is_dir():
        make_tree_writable(dst_dir)
    shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True, symlinks=True,
                    ignore=_ignore)
    return skipped


def _evidence_nested_links(src_dir: Path) -> list:
    """Relative paths of every symlink nested inside one evidence area."""
    out = []
    src_dir = Path(src_dir)
    for p in sorted(src_dir.rglob("*")):
        if p.is_symlink():
            out.append(p.relative_to(src_dir).as_posix())
    return out


def _materialise_evidence(src_dir: Path, dst_dir: Path):
    """Place one evidence area in the build tree without following nested links.

    Symlinking the area is the fast path, but it also exposes every nested link
    to the PDF compiler. When the area carries a nested link, copy it with the
    no-follow helper instead and return the links that were skipped.
    """
    nested = _evidence_nested_links(src_dir)
    if nested:
        return _copy_evidence_no_follow(src_dir, dst_dir), True
    try:
        os.symlink(str(Path(src_dir).resolve()), str(dst_dir),
                   target_is_directory=True)
        return [], False
    except OSError:
        # A platform without symlinks: a real copy is the fallback (correct,
        # only slower), never a silently missing file.
        return _copy_evidence_no_follow(src_dir, dst_dir), True


def compile_latex_pdf(pkg: Path, rel: str, out_pdf: Path,
                      timeout: int = LATEX_COMPILE_TIMEOUT,
                      keep_aux: bool = False, link_evidence: bool = False,
                      compact: bool = False) -> dict:
    r"""Compile ONE LaTeX root into `out_pdf`; never raises.

    The build runs inside a DISPOSABLE COPY of the package: `latexmk` writes
    `.aux/.log/.pdf/...` next to its sources, and those by-products must not
    appear inside a version corpus (a `.pdf` is not an auxiliary suffix, so it
    would change the corpus digest -- an end result). `keep_aux` keeps the
    difference-tracking copies in that copy: a tracking `.tex` that was rewired
    to `\input` its tracked siblings (see compile_tracking_pdfs) cannot build
    without them. `link_evidence` SYMLINKS the read-only evidence areas
    (`raw-data/`, `human-review-feedback/`) into that copy instead
    of dropping them: a manuscript that `\includepdf{raw-data/...}` or
    `\input`s a data fragment needs them on disk, and the areas can be huge --
    the stage sandboxes link them for the same reason. They are read-only
    inputs, never written through. `compact` runs `distill_pdf` on the build
    PDF BEFORE it is copied out, so a pdfTeX/xObject duplication blow-up never
    lands at full size in the package; the result is reported as `pdf_distill`.
    """
    # A failed re-render must not leave the PREVIOUS run's PDF at the recorded
    # path: the manifest says ok=False, but the persistent tree would still
    # serve stale bytes (F260). This must run BEFORE the tool check too: with no
    # latexmk the old PDF used to stay at the recorded render path.
    # A symlinked `pdfs/<label>` directory redirected the unlink and the copy
    # outside --root (F32). Validate the whole parent chain before touching it.
    try:
        _refuse_symlinked_parent(out_pdf)
    except (OSError, RuntimeError, ValueError) as e:            # noqa: BLE001
        return {"ok": False, "tool": None,
                "error": f"refusing to write the render: {e}",
                "skipped_links": []}
    if Path(out_pdf).is_symlink() or (Path(out_pdf).exists()
                                      and not Path(out_pdf).is_file()):
        return {"ok": False, "tool": None,
                "error": (f"refusing to write the render: {out_pdf} is a symlink or "
                          f"non-regular destination"),
                "skipped_links": []}
    with contextlib.suppress(OSError):
        Path(out_pdf).unlink()
    exe = shutil.which("latexmk")
    if not exe:
        return {"ok": False, "tool": None,
                "error": "latexmk is not on PATH; the LaTeX sources were not compiled"}
    src = pkg / rel
    links = _package_symlink_problems(pkg)
    if links:
        return {"ok": False, "tool": None,
                "error": "refusing to compile a package carrying symlink(s) "
                         + ", ".join(links[:6])
                         + (f" and {len(links) - 6} more" if len(links) > 6 else "")
                         + ": a linked source can pull outside content into the PDF"}
    work = None
    skipped_links: list = []
    try:
        work = Path(tempfile.mkdtemp(prefix="paper_pdf_"))
    except OSError as e:
        # The function documents "never raises": a read-only/full TMPDIR is a
        # recorded compile failure, not an exception out of the render pass
        # (F39).
        return {"ok": False, "tool": None,
                "error": f"{type(e).__name__}: {e}",
                "skipped_links": skipped_links}
    try:
        shutil.copytree(pkg, work, dirs_exist_ok=True,
                        # Name-based, not glob-based: the tracking token space is
                        # open (a1/wsent1/winner1/...), so _is_aux_doc() decides.
                        ignore=lambda _d, names: [
                            n for n in names
                            if n == "work" or n.startswith("~$")
                            or n.lower() in ("latexmkrc", ".latexmkrc")
                            or n in EVIDENCE_DIRNAMES
                            or (_is_aux_doc(n) and not keep_aux)])
        # copytree copies the source package's directory mode onto `work`;
        # a read-only package (e.g. a judge view) made the compile scratch
        # unwritable and valid TeX failed to build (F11).
        make_tree_writable(work)
        if link_evidence:
            for name in sorted(EVIDENCE_DIRNAMES):
                src_dir = pkg / name
                dst_dir = work / name
                if not src_dir.exists() or dst_dir.exists():
                    continue
                # A NESTED link inside the area must never reach the compiler:
                # following it copied outside content into the build tree and
                # the compiled PDF. The no-follow copy is used whenever the
                # area carries one, so the symlink fast path is safe.
                links, copied = _materialise_evidence(src_dir, dst_dir)
                skipped_links.extend(links)
                if links:
                    print(f"warning: skipped {len(links)} nested symlink(s) "
                          f"while copying the evidence area {src_dir} into the PDF "
                          f"build tree (a link is not build content): "
                          + ", ".join(links[:5]), file=sys.stderr)
        # The package may itself ship a PDF named like the compiled output (a
        # previous render). Leaving it in the build copy meant a compiler that
        # exited 0 WITHOUT writing anything still looked successful: the stale
        # bytes passed the is_file()/size test and were copied to out_pdf. The
        # build copy starts from a fresh output path; only THIS invocation can
        # produce the PDF that is reported.
        with contextlib.suppress(OSError):
            (work / rel).with_suffix(".pdf").unlink()
        # Compile from the PACKAGE ROOT, not from the master's own directory:
        # a root like `sub/main.tex` that says `\input{sec}` or
        # `\includegraphics{figures/x}` resolves those against the package root.
        # `-outdir` keeps the PDF beside the master, and TEXINPUTS carries both
        # the package root and the master's directory so a master-relative
        # reference still resolves. Passing only `Path(rel).name` from
        # `work/sub` made the compile fail with "File `sec.tex' not found".
        _master_dir = Path(rel).parent
        _outdir = "." if str(_master_dir) in ("", ".") else str(_master_dir)
        # `-norc` refuses the package/user latexmkrc: a package-supplied rc
        # file would execute arbitrary Perl at render time (F14). The build
        # copy also excludes the rc files above.
        argv = [exe, "-norc", "-pdf", "-interaction=nonstopmode", "-halt-on-error",
                f"-outdir={_outdir}", rel]
        _env = dict(os.environ)
        _texinputs = [str(work),
                      str((work / _master_dir).resolve())]
        if _env.get("TEXINPUTS"):
            _texinputs.append(_env["TEXINPUTS"])
        # A trailing separator appends TeX's default search path.
        _env["TEXINPUTS"] = os.pathsep.join(_texinputs) + os.pathsep
        # latexmk spawns pdflatex/bibtex children. `run_bounded` starts it in its
        # own process group, kills the GROUP on timeout, and drains stdout and
        # stderr through capped reader threads: the old TemporaryFile pair wrote
        # UNBOUNDED bytes to disk and only checked the size after `proc.wait()`,
        # so an error loop under -interaction=nonstopmode could fill TMPDIR for
        # the whole timeout before the budget was ever consulted (F142).
        try:
            proc_rc, out_b, err_b = run_bounded(
                argv, timeout=timeout, cwd=str(work), env=_env)
        except ToolOutputOverBudget as e:
            return {"ok": False, "tool": "latexmk", "pages": 0,
                    "error": f"latexmk output over the {MAX_TOOL_OUTPUT_BYTES}-byte budget "
                             f"({e}); refusing it",
                    "skipped_links": skipped_links}
        out = (out_b or b"").decode("utf-8", "replace") \
            + (err_b or b"").decode("utf-8", "replace")
        pdf = (work / rel).with_suffix(".pdf")
        # A non-empty file is not a render. The reuse path already refuses a
        # file pdf_signature_problem() rejects; the first compile must apply
        # the same check or the two runs disagree about the same artifact.
        sig_problem = ""
        if proc_rc == 0:
            if not pdf.is_file():
                sig_problem = "latexmk exited 0 without writing a PDF"
            elif pdf.stat().st_size <= 0:
                sig_problem = "latexmk wrote an empty PDF"
            else:
                sig_problem = (pdf_signature_problem(pdf)
                               or _render_output_body_problem(pdf) or "")
        ok = bool(proc_rc == 0 and not sig_problem)
        distill = None
        if ok:
            # Compact in the DISPOSABLE build copy, before the bytes land in
            # the package: pdfTeX can copy a shared matplotlib XObject
            # dictionary once per included page (the 391 MB tracking PDF).
            if compact:
                distill = distill_pdf(pdf)
            out_pdf.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(pdf, out_pdf)
        # Keep the diagnostics the operator can act on. The old filter tested
        # `ln.startswith("!")` on the UNSTRIPPED line (an indented TeX error was
        # dropped) and kept only `!` lines, so a missing \input, a package error
        # and every bibtex failure fell back to the generic exit-code sentence
        # (F80). `!` lines stay FIRST (the `error` field's first line must name
        # the cause); latexmk/bibtex lines follow as context. When nothing
        # matches, keep the last non-empty context lines rather than discarding
        # the only evidence of the cause.
        clean = [ln.strip() for ln in out.splitlines() if ln.strip()]
        hard = [ln for ln in clean if ln.startswith("!")]
        rest = [ln for ln in clean
                if not ln.startswith("!")
                and (ln.startswith("Latexmk:") or "error" in ln.lower())]
        errors = (hard + rest)[:5]
        if not errors and not ok:
            errors = clean[-3:]
        result = {"ok": ok, "tool": "latexmk",
                  "pages": _pdf_page_count(out_pdf) if ok else 0,
                  "error": (None if ok else
                            (errors[0] if errors
                             else (sig_problem or
                                   f"latexmk exited {proc_rc} without a PDF"))[:300]),
                  "errors": errors, "skipped_links": skipped_links}
        if compact:
            result["pdf_distill"] = distill
        return result
    except (OSError, subprocess.SubprocessError, shutil.Error) as e:    # noqa: BLE001
        return {"ok": False, "tool": "latexmk", "error": f"{type(e).__name__}: {e}",
                "skipped_links": skipped_links}
    finally:
        # latexmk/aux files and a copied read-only directory can defeat plain
        # rmtree; the pipeline owns this tree, so force the write bits back and
        # report a tree that still survives instead of leaking it silently.
        if not rmtree_force(work, ignore_errors=True):
            print(f"warning: could not remove the temporary LaTeX build tree {work}",
                  file=sys.stderr)


def _pdf_text_tokens(pdf: Path):
    """Counter of the PDF's extractable word tokens; None when unprovable."""
    from collections import Counter
    exe = shutil.which("pdftotext")
    if not exe:
        return None
    try:
        rc, out_b, _err_b = run_bounded([exe, "-q", str(pdf), "-"], timeout=120)
    except Exception:                                          # noqa: BLE001 -- never raises
        return None
    if rc != 0:
        return None
    # Unicode word tokens, not ASCII only: two different Cyrillic/CJK texts
    # shared the same ASCII token ("2024"), so a distill that lost all
    # non-Latin text looked identical; a pure non-Latin PDF yielded no tokens
    # and could never be distilled.
    try:
        text = (out_b or b"").decode("utf-8", "replace")
    except (UnicodeDecodeError, AttributeError):
        return None
    words = re.findall(r"[^\W_]+", text, re.UNICODE)
    if not words:
        return None
    return Counter(w.lower() for w in words)


def _text_multiset_overlap(a, b) -> float:
    """Multiset intersection over the larger token total (1.0 = same words)."""
    if not a or not b:
        return 0.0
    return sum((a & b).values()) / max(sum(a.values()), sum(b.values()))


def _pdf_text_digest(pdf: Path) -> str:
    """Digest of a PDF's extractable text; "" when it cannot be proven.

    Distilling re-encodes images, which is acceptable; it must never change the
    WORDS. Both sides are compared with this digest before the distilled file
    replaces the original. "" means "cannot prove" (no `pdftotext`, a non-zero
    exit, an over-budget run): the caller then falls back to the page-count
    proof it already had and records `text_verified: False`, rather than
    treating an unprovable comparison as equality.
    """
    exe = shutil.which("pdftotext")
    if not exe:
        return ""
    try:
        rc, out_b, _err_b = run_bounded([exe, "-q", str(pdf), "-"], timeout=120)
    except Exception:                                          # noqa: BLE001 -- never raises
        return ""
    if rc != 0:
        return ""
    return hashlib.sha256(out_b or b"").hexdigest()


def distill_pdf(pdf: Path, timeout: int = PDF_DISTILL_TIMEOUT,
                min_bytes: int = TRACKING_PDF_DISTILL_MIN_BYTES) -> dict:
    """Deduplicate a large tracking PDF with Ghostscript; never raises.

    WHY THIS EXISTS. `pdfTeX` copies the WHOLE shared resource dictionary of an
    included page for every `\\includegraphics[page=N]`. The 2026-11-29
    `cnb-to35` supplementary package included a matplotlib figure PDF whose 22
    pages share one `/XObject` dictionary; the tracking PDF had **69,710 image
    objects** but only **2,988 distinct image payloads** (362 MB of image
    streams for 19.1 MB of unique images) and was 391 MB for 52 pages. The
    delivered PDF was small only because it had already been through
    Ghostscript; the tracking PDFs were raw latexmk output.

    The original is replaced only when Ghostscript produces a complete PDF with
    the same page count and fewer bytes. Otherwise the original is left
    untouched (a gs failure is a WARNING on the tracking row, never a failed
    round). A file below `min_bytes` is not touched. The Ghostscript temp
    directory is pinned inside this invocation because a read-only TMPDIR made
    `gs` fail with `Could not open temporary file /tmp/gs_XXXXXX`.
    """
    source = Path(pdf)
    try:
        before = int(source.stat().st_size)
    except OSError as e:
        return {"ok": False, "tool": "gs", "before": 0, "after": 0,
                "error": f"{type(e).__name__}: {e}"}
    if before < max(0, int(min_bytes)):
        return {"ok": True, "tool": "gs", "before": before, "after": before,
                "skipped": "below-threshold"}
    if source.is_symlink() or not source.is_file():
        return {"ok": False, "tool": "gs", "before": before, "after": before,
                "error": "the PDF is missing, non-regular or a symlink"}
    # gs runs with cwd=the PDF's directory; a relative input would resolve
    # against that directory a second time (`tmp/x.pdf` -> `tmp/tmp/x.pdf`).
    pdf = source.resolve()
    exe = shutil.which("gs") or shutil.which("gswin64c")
    if not exe:
        return {"ok": False, "tool": "gs", "before": before, "after": before,
                "skipped": "gs-not-found",
                "error": "Ghostscript is not on PATH; the large tracking PDF was kept"}
    tmpdir = None
    out = None
    try:
        # Keep BOTH the gs scratch directory and the output beside the PDF:
        # a read-only /tmp made gs fail with "Could not open temporary file
        # /tmp/gs_XXXXXX" even though the package directory was writable.
        try:
            tmpdir = tempfile.mkdtemp(prefix="paper_gs_", dir=str(Path(pdf).parent))
        except OSError:
            tmpdir = tempfile.mkdtemp(prefix="paper_gs_")
        fd, out_name = tempfile.mkstemp(prefix=".tracking-distill-", suffix=".pdf",
                                        dir=str(Path(pdf).parent))
        os.close(fd)
        out = Path(out_name)
        env = os.environ.copy()
        # Ghostscript's own scratch files use TMPDIR; a read-only /tmp made it
        # fail before it could even open the input (2026-11-29 run).
        for key in ("TMPDIR", "TMP", "TEMP"):
            env[key] = tmpdir
        # Prove the WORDS before any replacement: the page count below only
        # proves the document is as long, not that it says the same thing.
        before_text = _pdf_text_digest(Path(pdf))
        argv = [exe, "-q", "-dNOPAUSE", "-dBATCH", "-dSAFER",
                "-sDEVICE=pdfwrite", "-dCompatibilityLevel=1.5",
                "-dPDFSETTINGS=/prepress", "-dDetectDuplicateImages=true",
                f"-sOutputFile={out}", str(pdf)]
        try:
            rc, out_b, err_b = run_bounded(argv, timeout=timeout,
                                           cwd=str(Path(pdf).parent), env=env)
        except ToolOutputOverBudget as e:
            return {"ok": False, "tool": "gs", "before": before, "after": before,
                    "error": f"gs output over the {MAX_TOOL_OUTPUT_BYTES}-byte budget "
                             f"({e}); the original PDF was kept"}
        if rc != 0:
            text = (err_b or out_b or b"").decode("utf-8", "replace")
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            return {"ok": False, "tool": "gs", "before": before, "after": before,
                    "error": (lines[-1] if lines else f"gs exited {rc}")[:300]}
        problem = pdf_signature_problem(out) or _render_output_body_problem(out)
        if problem:
            return {"ok": False, "tool": "gs", "before": before, "after": before,
                    "error": f"gs output is not a complete PDF: {problem}"}
        before_pages = _pdf_page_count(Path(pdf))
        after_pages = _pdf_page_count(out)
        if not before_pages or not after_pages or after_pages != before_pages:
            # FAIL CLOSED when the page count cannot be PROVEN: a stub whose
            # signature and trailer are intact (and pdfinfo is unavailable)
            # used to replace the real file with 15 bytes.
            return {"ok": False, "tool": "gs", "before": before, "after": before,
                    "error": (f"the page count could not be verified "
                              f"({before_pages} -> {after_pages}); the original PDF "
                              f"was kept")}
        after = int(out.stat().st_size)
        if after <= 0 or after >= before:
            return {"ok": True, "tool": "gs", "before": before, "after": before,
                    "skipped": "not-smaller"}
        after_text = _pdf_text_digest(out)
        text_verified = bool(before_text and after_text)
        # A byte-identical text digest is the exact proof. When it differs, gs
        # may have re-encoded a font or re-flowed one hyphenated token, so the
        # fallback is a token-multiset comparison: a real content loss (a
        # dropped page, caption or table row) moves it far below the floor,
        # extraction noise stays at ~0.9999 (the 2026-12-01 391 MB render:
        # 20.4 MB out, overlap 0.999963).
        text_similarity = 1.0 if text_verified and before_text == after_text else 0.0
        if text_verified and before_text != after_text:
            before_tokens = _pdf_text_tokens(Path(pdf))
            after_tokens = _pdf_text_tokens(out)
            text_similarity = (_text_multiset_overlap(before_tokens, after_tokens)
                               if before_tokens and after_tokens else 0.0)
        if text_verified and text_similarity < PDF_TEXT_SIMILARITY_MIN:
            # A distilled render whose WORDS changed is not a cheaper copy of
            # the same document: keep the original and say so. Font
            # re-encoding / one re-flowed hyphenated token is extraction
            # noise (~0.9999); a dropped page, caption or row is far below
            # the floor.
            return {"ok": False, "tool": "gs", "before": before, "after": before,
                    "error": ("gs changed the extractable text "
                              f"(token overlap {text_similarity:.4f} < "
                              f"{PDF_TEXT_SIMILARITY_MIN}); the original PDF was kept")}
        try:
            shutil.copymode(pdf, out)
        except OSError:
            pass
        os.replace(out, pdf)
        out = None
        return {"ok": True, "tool": "gs", "before": before, "after": after,
                "pages": after_pages, "ratio": round(after / before, 4),
                "text_verified": text_verified,
                "text_similarity": round(text_similarity, 6),
                "text_exact": bool(text_verified and before_text == after_text)}
    except (OSError, subprocess.SubprocessError) as e:
        return {"ok": False, "tool": "gs", "before": before, "after": before,
                "error": f"{type(e).__name__}: {e}"}
    finally:
        if out is not None:
            with contextlib.suppress(OSError):
                out.unlink()
        if tmpdir:
            rmtree_force(tmpdir, ignore_errors=True)


def convert_docx_to_pdf_persistent(docx: Path, out_dir: Path,
                                   timeout: int = PDF_CONVERT_TIMEOUT) -> dict:
    """Convert one DOCX to `<out_dir>/<stem>.pdf`; never raises."""
    try:
        res = render_docx_visual(docx, out_dir, None, timeout=timeout, page_images=False)
        return {"ok": bool(res.get("ok")), "tool": res.get("renderer"),
                "pages": res.get("pages") or 0, "error": res.get("error"),
                "fallbacks": res.get("fallbacks")}
    except Exception as e:                                              # noqa: BLE001
        return {"ok": False, "tool": None, "error": f"{type(e).__name__}: {e}"}


def _pdf_previous_records(stored: dict) -> dict:
    """{(label, rel): record} of a stored PDF manifest (for idempotent reuse).

    A hand-edited/partially-written manifest can carry any JSON shape under
    `sets`/`documents`; the top-level guard alone still crashed the pass with
    AttributeError. Entries of the wrong shape are unusable data, not a
    reason to abort `track`/`decide` (F121).
    """
    if not isinstance(stored, dict):
        return {}
    out = {}
    sets = stored.get("sets")
    for s in sets if isinstance(sets, list) else []:
        if not isinstance(s, dict):
            continue
        documents = s.get("documents")
        for d in documents if isinstance(documents, list) else []:
            if not isinstance(d, dict):
                continue
            out[(str(s.get("label") or ""), str(d.get("rel") or ""))] = d
    return out


def _docx_pdf_target(out_dir: Path, stem: str, latex_targets: set,
                     docx_defaults=(), chosen=()) -> Path:
    """The DOCX render path, moved aside when a LaTeX root owns `<stem>.pdf`.

    A package may legitimately carry `main.tex` and `main.docx`; both used to
    write `pdfs/<label>/main.pdf`, and the DOCX conversion silently overwrote
    the LaTeX render while both manifest rows reported ok. The moved-aside name
    must itself be free: a document actually named `main-docx.docx` renders to
    `main-docx.pdf`, so that name is skipped too.
    """
    target = Path(out_dir) / (stem + ".pdf")
    if target.resolve() not in latex_targets and target.resolve() not in chosen:
        return target
    base = stem + "-docx"
    n = 1
    while True:
        candidate = Path(out_dir) / (base + (".pdf" if n == 1 else f"-{n}.pdf"))
        resolved = candidate.resolve()
        if resolved not in latex_targets and resolved not in docx_defaults \
                and resolved not in chosen:
            return candidate
        n += 1


def _pdf_render_jobs(sources: list, out_root: Path, latex_gaps=None) -> tuple:
    """Plan collision-resolved LaTeX and DOCX output paths for a corpus."""
    pkg_sources = [s for s in sources if not s[1]]
    latex_targets = set()
    latex_jobs = []
    for src, _prefix, _excluded in pkg_sources:
        if not src.is_dir():
            continue
        for rel in latex_root_documents(src, gaps=latex_gaps):
            if rel.split("/", 1)[0] == CODE_DIR:
                continue
            out_pdf = Path(out_root) / Path(rel).with_suffix(".pdf")
            # `main.tex` and `main.ltx` both want `main.pdf`. Give the later
            # root a path that names its source extension instead of silently
            # overwriting the first render (F76).
            if out_pdf.resolve() in latex_targets:
                _stem, _ext = Path(rel).stem, Path(rel).suffix.lstrip(".")
                _n = 1
                while True:
                    _cand = (Path(out_root) / Path(rel).parent
                             / (f"{_stem}-{_ext}" + ("" if _n == 1 else f"-{_n}") + ".pdf"))
                    if _cand.resolve() not in latex_targets:
                        out_pdf = _cand
                        break
                    _n += 1
            latex_targets.add(out_pdf.resolve())
            latex_jobs.append((src, rel, out_pdf))
    # Every DOCX's default render path. A moved-aside name must avoid these:
    # `main-docx.docx` legitimately renders to `main-docx.pdf`, which is exactly
    # the name the colliding `main.docx` would otherwise be moved to.
    docx_defaults = set()
    files = list_track_files(sources, exts=(".docx",))
    for f in files:
        if f["rel"].split("/", 1)[0] == CODE_DIR:
            continue
        docx_defaults.add(
            (Path(out_root) / Path(f["rel"]).with_suffix(".pdf")).resolve())
    chosen = set()
    docx_jobs = []
    for f in files:
        if f["rel"].split("/", 1)[0] == CODE_DIR:
            continue
        out_dir = out_root / Path(f["rel"]).parent
        out_pdf = _docx_pdf_target(out_dir, f["path"].stem, latex_targets,
                                   docx_defaults, chosen)
        chosen.add(out_pdf.resolve())
        docx_jobs.append((f, out_pdf))
    return latex_jobs, docx_jobs


def render_pdf_set(ctx: Ctx, label: str, sources: list, out_root: Path,
                   previous: dict = None, skip_existing_in: Path = None) -> list:
    """Compile/convert one (label, sources) set; never raises.

    `skip_existing_in` (optional) is a package path; a source whose
    collision-resolved output PDF already exists beside it is not compiled.
    This lets final publication fill only missing PDFs, using exactly the same
    output-name resolution as an ordinary render.
    """
    docs, previous = [], previous or {}
    skip_existing = Path(skip_existing_in) if skip_existing_in is not None else None
    latex_gaps = []
    pkg_sources = [s for s in sources if not s[1]]
    latex_jobs, docx_jobs = _pdf_render_jobs(sources, out_root, latex_gaps)
    skipped_latex = set()
    if skip_existing is not None:
        skipped_latex = {rel for _, rel, pdf in latex_jobs
                         if (skip_existing / pdf.relative_to(out_root)).exists()}
        latex_jobs = [job for job in latex_jobs if job[1] not in skipped_latex]
    # latex_jobs was built in exactly this iteration order; an iterator keeps
    # duplicate (src, rel) entries from collapsing in a dict.
    _latex_jobs = iter(latex_jobs)
    for src, _prefix, excluded in pkg_sources:
        if not src.is_dir():
            continue
        # LaTeX roots first (they carry the pages), then the .docx documents.
        # The cache must key on EVERY compile input, not just the root .tex:
        # an unchanged root with a changed \input, .bib, figure or .sty was
        # served a stale PDF as "this version's render".
        _latex_digest = manifest_digest(hash_manifest(
            src, follow_dir_links=True, on_error="<unreadable>"))
        for rel in latex_root_documents(src):
            if rel.split("/", 1)[0] == CODE_DIR or rel in skipped_latex:
                continue
            digest = _latex_digest
            # The two directory scans can disagree if a file appeared or
            # vanished between them; a bare `next()` then raised StopIteration
            # out of a function documented "never raises" (F063).
            _job = next(_latex_jobs, None)
            if _job is None:
                docs.append({"rel": rel, "kind": "latex", "out": "", "sha256": digest,
                             "out_sha256": "", "ok": False, "tool": None, "pages": 0,
                             "error": "the LaTeX job list changed between scans "
                                      "(the directory was modified during the render pass)"})
                continue
            _job_src, _job_rel, out_pdf = _job
            if str(_job_rel) != str(rel) or Path(_job_src) != Path(src):
                docs.append({"rel": rel, "kind": "latex", "out": "", "sha256": digest,
                             "out_sha256": "", "ok": False, "tool": None, "pages": 0,
                             "error": "the LaTeX job list no longer matches the directory "
                                      "scan (the directory was modified during the render "
                                      "pass)"})
                continue
            rec = _reuse_pdf_record(previous, label, rel, digest, out_pdf, "latex")
            if rec is None:
                # The evidence areas are read-only INPUTS the manuscript may
                # legitimately include (`\includepdf{raw-data/...}`): they are
                # linked into the build workspace, exactly like a stage sandbox.
                # `compact` distils a pathological build IN the disposable copy:
                # a persistent render is compiled from the same sources as a
                # tracking build, so it hits the same pdfTeX shared-/XObject
                # blow-up (four 391 MB renders on the cnb-to36 2026-11-30 run).
                res = compile_latex_pdf(src, rel, out_pdf, link_evidence=True, compact=True)
                rec = {"rel": rel, "kind": "latex", "out": out_pdf.relative_to(ctx.root).as_posix(),
                       "sha256": digest,
                       "out_sha256": (_pdf_out_digest(out_pdf)
                                      if bool(res.get("ok")) else ""),
                       "ok": bool(res.get("ok")), "tool": res.get("tool"),
                       "pages": res.get("pages") or 0, "error": res.get("error")}
                if res.get("pdf_distill") is not None:
                    # Recorded, not silent: a render the operator sees must say
                    # whether the bytes on disk are the compiler's or gs's.
                    rec["pdf_distill"] = res.get("pdf_distill")
            docs.append(rec)
    for f, out_pdf in docx_jobs:
        docx = f["path"]
        rel = f["rel"]
        out_dir = out_root / Path(rel).parent
        if skip_existing is not None:
            if (skip_existing / out_pdf.relative_to(out_root)).exists():
                continue
        # The LaTeX branch refuses a symlinked parent (F32); the DOCX branch
        # passed `out_dir` straight to the converter, so `pdfs/<label>` could be
        # a link and the render landed outside --root. Validate the same chain
        # BEFORE reusing or writing anything.
        try:
            _refuse_symlinked_parent(out_pdf)
        except (OSError, RuntimeError, ValueError) as e:        # noqa: BLE001
            docs.append({"rel": rel, "kind": "docx", "out": "", "sha256": f["digest"],
                         "out_sha256": "", "ok": False, "tool": None, "pages": 0,
                         "error": f"refusing to write the render: {e}"})
            continue
        if out_pdf.is_symlink() or (out_pdf.exists() and not out_pdf.is_file()):
            docs.append({"rel": rel, "kind": "docx",
                         "out": out_pdf.relative_to(ctx.root).as_posix(),
                         "sha256": f["digest"], "out_sha256": "", "ok": False,
                         "tool": None, "pages": 0,
                         "error": (f"refusing to write the render: {out_pdf} is a "
                                   f"symlink or non-regular destination")})
            continue
        rec = _reuse_pdf_record(previous, label, rel, f["digest"], out_pdf, "docx")
        if rec is None:
            with contextlib.suppress(OSError):
                out_pdf.unlink()          # never leave a stale PDF (F260)
            try:
                if out_pdf.name == docx.stem + ".pdf":
                    res = convert_docx_to_pdf_persistent(docx, out_dir)
                else:
                    # The renderer always writes `<out_dir>/<stem>.pdf`, so give
                    # the colliding DOCX its own directory and move the result
                    # to the distinct name; the LaTeX render is never touched.
                    # `out_dir` exists only when the LaTeX compile above
                    # succeeded (or the caller pre-created it), so create it
                    # before mkdtemp: a failed LaTeX render must still leave the
                    # DOCX attempt recorded, never raise out of render_pdf_set.
                    out_dir.mkdir(parents=True, exist_ok=True)
                    _tmp = Path(tempfile.mkdtemp(prefix=".docx-pdf-", dir=str(out_dir)))
                    try:
                        res = convert_docx_to_pdf_persistent(docx, _tmp)
                        _made = _tmp / (docx.stem + ".pdf")
                        if res.get("ok") and _made.is_file():
                            out_dir.mkdir(parents=True, exist_ok=True)
                            shutil.move(str(_made), str(out_pdf))
                        elif res.get("ok"):
                            # The renderer claimed success but wrote nothing:
                            # the manifest must not record a PDF that does not
                            # exist (F088).
                            res = dict(res, ok=False,
                                       error="the renderer reported success but wrote no PDF")
                    finally:
                        shutil.rmtree(_tmp, ignore_errors=True)
            except OSError as e:
                # The set directory can be blocked by a FILE (or a parent that is
                # not a directory): `out_dir.mkdir` raised FileExistsError and
                # aborted the whole persistent-PDF pass, although this function
                # promises "never raises" and every other failure here is a
                # recorded WARNING (F170). Record this document and continue.
                res = {"ok": False,
                       "error": f"the render directory could not be created: "
                                f"{type(e).__name__}: {e}"}
            rec = {"rel": rel, "kind": "docx",
                   "out": out_pdf.relative_to(ctx.root).as_posix(),
                   "sha256": f["digest"],
                   "out_sha256": (_pdf_out_digest(out_pdf)
                                  if bool(res.get("ok")) else ""),
                   "ok": bool(res.get("ok")),
                   "tool": res.get("tool"), "pages": res.get("pages") or 0,
                   "error": res.get("error"), "fallbacks": res.get("fallbacks")}
        docs.append(rec)
    # A `.tex` the bounded reader refused is not a compile root, but it is also
    # not "a package with no such document": record the failed row so the
    # manifest says what was NOT examined (F159).
    for _line in dict.fromkeys(latex_gaps):
        _rel = _line.split(":", 1)[0]
        if _rel.split("/", 1)[0] == CODE_DIR:
            continue
        docs.append({"rel": _rel, "kind": "latex", "out": "",
                     "sha256": "", "out_sha256": "", "ok": False, "tool": None,
                     "pages": 0, "error": _line})
    return docs


PUBLISHED_PDF_LABEL = "final_clean"


def _published_pdf_source_plan(ctx: Ctx, pkg: Path, out_root: Path) -> list:
    """[(rel, kind, out_pdf, digest)] for every pkg render source in render order.

    Mirrors render_pdf_set's collision-resolved target naming so a repeat
    publication can identify the sources whose PDFs were skipped and merge
    their prior manifest records back (F30).
    """
    pkg = Path(pkg)
    out_root = Path(out_root)
    sources = [(pkg, "", ())]
    plan = []
    latex_gaps = []
    latex_targets = set()
    _used = set()
    _latex_digest = manifest_digest(hash_manifest(
        pkg, follow_dir_links=True, on_error="<unreadable>"))
    for rel in latex_root_documents(pkg, gaps=latex_gaps):
        if rel.split("/", 1)[0] == CODE_DIR:
            continue
        out_pdf = out_root / Path(rel).with_suffix(".pdf")
        if out_pdf.resolve() in _used:
            _stem, _ext = Path(rel).stem, Path(rel).suffix.lstrip(".")
            _n = 1
            while True:
                _cand = (out_root / Path(rel).parent
                         / (f"{_stem}-{_ext}" + ("" if _n == 1 else f"-{_n}")
                            + ".pdf"))
                if _cand.resolve() not in _used:
                    out_pdf = _cand
                    break
                _n += 1
        _used.add(out_pdf.resolve())
        latex_targets.add(out_pdf.resolve())
        plan.append((rel, "latex", out_pdf, _latex_digest))
    docx_defaults = set()
    for f in list_track_files(sources, exts=(".docx",)):
        if f["rel"].split("/", 1)[0] == CODE_DIR:
            continue
        docx_defaults.add(
            (out_root / Path(f["rel"]).with_suffix(".pdf")).resolve())
    chosen = set()
    for f in list_track_files(sources, exts=(".docx",)):
        if f["rel"].split("/", 1)[0] == CODE_DIR:
            continue
        rel = f["rel"]
        out_pdf = _docx_pdf_target(
            out_root / Path(rel).parent, Path(f["path"]).stem,
            latex_targets, docx_defaults, chosen)
        chosen.add(out_pdf.resolve())
        plan.append((rel, "docx", out_pdf, f["digest"]))
    return plan


def _store_published_pdf_set(out_root: Path, stored: dict, root: Path,
                             docs: list) -> None:
    """Record the final-package render in the persistent PDF manifest."""
    old_final = next((s for s in (stored.get("sets") or [])
                      if isinstance(s, dict)
                      and str(s.get("label")) == PUBLISHED_PDF_LABEL), None)
    same_docs = bool(old_final is not None
                     and old_final.get("documents") == docs)
    sets = [s for s in (stored.get("sets") or [])
            if isinstance(s, dict)
            and str(s.get("label")) != PUBLISHED_PDF_LABEL]
    sets.append({
        "label": PUBLISHED_PDF_LABEL, "round": None, "version": None,
        "note": "editable sources in the published final package; missing PDFs are "
                "compiled into that package",
        "documents": docs,
    })
    notes = stored.get("notes")
    manifest = {
        "generated": (stored.get("generated")
                      if same_docs and stored.get("generated") else utcnow()),
        "pipeline_root": str(stored.get("pipeline_root") or root),
        "sets": sets,
        "notes": notes if isinstance(notes, list) else [],
    }
    write_json_atomic(out_root / PDF_MANIFEST, manifest)
    write_text_atomic(out_root / "README.md", pdf_readme(manifest))


def ensure_published_pdfs(ctx: Ctx, pkg: Path) -> dict:
    """Compile missing PDFs into the published package; never raises.

    The champion pin may legitimately omit a compiled PDF whose editable source
    was revised. Publication has already verified the pin and advanced every
    generation counter, so rendering now uses the delivered names. The render
    pass skips every document whose collision-resolved PDF already exists,
    through the persistent PDF cache at `<root>/pdfs/final_clean`; a repeat
    `decide` reuses those bytes (source digest + output digest checked), keeping
    the final directory and ZIP byte-stable. Existing PDFs are never overwritten,
    and the reviewed source files stay untouched. A render failure is recorded
    for the caller, never raised.
    """
    pkg = Path(pkg)
    result = {"label": PUBLISHED_PDF_LABEL, "documents": [], "written": [],
              "skipped_already_present": [], "failed": []}
    try:
        root = Path(ctx.root)
        out_root = ensure_aux_output_root(root, PDF_DIRNAME)
        stored = read_json(out_root / PDF_MANIFEST)
        stored = stored if isinstance(stored, dict) else {}
        previous = _pdf_previous_records(stored)
        docs = render_pdf_set(ctx, PUBLISHED_PDF_LABEL, [(pkg, "", ())],
                              out_root / PUBLISHED_PDF_LABEL, previous,
                              skip_existing_in=pkg)
        result["documents"] = docs
        # Sources whose PDF already exists beside them are skipped by
        # render_pdf_set and therefore absent from `docs`; record them as
        # skipped and merge any prior final_clean record back so a repeat
        # decide does not wipe the persistent manifest (F30).
        skipped_store = []
        try:
            plan = _published_pdf_source_plan(ctx, pkg, out_root)
        except Exception:                                            # noqa: BLE001
            plan = []
        rendered_rels = {str(rec.get("rel") or "") for rec in docs
                         if isinstance(rec, dict)}
        for rel, kind, out_pdf, digest in plan:
            if rel in rendered_rels:
                continue
            pkg_target = pkg / out_pdf.relative_to(out_root)
            if not pkg_target.exists():
                continue
            result["skipped_already_present"].append({
                "source": rel,
                "pdf": pkg_target.relative_to(pkg).as_posix(),
            })
            prev = previous.get((PUBLISHED_PDF_LABEL, rel))
            if (isinstance(prev, dict) and prev.get("ok")
                    and str(prev.get("rel") or "") == rel):
                skipped_store.append(dict(prev))
        for rec in docs:
            if not isinstance(rec, dict):
                continue
            rel = str(rec.get("rel") or "")
            if not rec.get("ok"):
                result["failed"].append({"source": rel, "error": rec.get("error")})
                continue
            rendered = Path(str(rec.get("out") or ""))
            target = pkg / Path(rel).with_suffix(".pdf")
            if rendered.name and rendered.name != target.name:
                target = target.with_name(rendered.name)
            if target.exists():
                result["skipped_already_present"].append(
                    {"source": rel, "pdf": target.relative_to(pkg).as_posix()})
                continue
            source_pdf = root / rendered
            if not source_pdf.is_file():
                result["failed"].append({
                    "source": rel,
                    "error": "the render reported success but its output is missing",
                })
                continue
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source_pdf, target)
            except OSError as exc:
                result["failed"].append({
                    "source": rel, "error": f"{type(exc).__name__}: {exc}",
                })
                continue
            result["written"].append({
                "source": rel, "pdf": target.relative_to(pkg).as_posix(),
                "sha256": _pdf_out_digest(target),
            })
        _store_published_pdf_set(out_root, stored, root,
                                 docs + skipped_store)
    except Exception as exc:                                      # noqa: BLE001
        result["failed"].append({
            "source": None, "error": f"{type(exc).__name__}: {exc}",
        })
    for fail in result.get("failed") or []:
        print(f"[decide] WARNING: final-package PDF not rendered for "
              f"{fail.get('source') or 'the package'}: "
              f"{str(fail.get('error') or '')[:240]}")
    return result


def _pdf_out_digest(path: Path) -> str:
    """The output digest, or "" when it cannot be read.

    `render_pdf_set` promises it never raises: an output parent that became a
    symlink/unreadable (or a converter that raced the read) must be recorded as
    a failed document, not abort the whole PDF pass.
    """
    try:
        return sha256_file(path) if Path(path).is_file() else ""
    except (OSError, RuntimeError, ValueError):
        return ""


def _reuse_pdf_record(previous: dict, label: str, rel: str, digest: str,
                      out_pdf: Path, kind: str) -> dict:
    """The stored record for an unchanged source, when its PDF is still valid.

    The record's `ok` is a claim from the earlier run, not a property of the
    bytes on disk now: the output may have been truncated, replaced or only
    partly written. A cached render must pass the same PDF signature check the
    renderer is held to, or a corrupt file would be reused as `ok=True` for as
    long as its source digest is unchanged (PR151-164).
    """
    rec = previous.get((label, rel))
    try:
        cached_digest = sha256_file(out_pdf) if out_pdf.is_file() else None
    except OSError:
        # A symlink/FIFO planted at the recorded render path makes
        # `sha256_file` raise ELOOP; `render_pdf_set` is documented never to
        # raise, so a bad cache probe is a cache MISS (F015).
        return None
    if (rec and rec.get("ok") and rec.get("sha256") == digest and rec.get("kind") == kind
            and cached_digest is not None and out_pdf.stat().st_size > 0
            and rec.get("out_sha256")
            and rec.get("out_sha256") == cached_digest
            and not pdf_signature_problem(out_pdf)
            and not _render_output_body_problem(out_pdf)):
        fresh = dict(rec)
        fresh["cached"] = True
        return fresh
    return None


def run_pdf_conversion(ctx: Ctx, rounds=None, versions=None, include_original: bool = True,
                       quiet: bool = False) -> dict:
    """Compile/convert every requested version (and the original) into <root>/pdfs/."""
    # An explicit empty list means "no rounds", not "every round": `or` would
    # collapse it and render the whole run.
    rounds = [int(r) for r in (rounds if rounds is not None
                               else range(1, ctx.rounds_count() + 1))]
    versions = None if versions is None else list(versions)
    out_root = ensure_aux_output_root(ctx.root, PDF_DIRNAME)
    stored = read_json(out_root / PDF_MANIFEST)
    if not isinstance(stored, dict):
        # `read_json` returns whatever JSON value is on disk: a bare list used
        # to crash later with AttributeError (F117).
        stored = {}
    previous = _pdf_previous_records(stored)
    # Like the tracking manifest, this one ACCUMULATES: a `track --round 2`
    # refreshes round 2's rows and keeps every other recorded set (and its
    # up-to-date check, so an unchanged source is never re-rendered).
    stored_value = stored.get("sets")
    stored_sets = ([s for s in stored_value if isinstance(s, dict)]
                   if isinstance(stored_value, list) else [])
    prev_sets = {str(s.get("label")): s for s in stored_sets}
    set_order = [str(s.get("label")) for s in stored_sets]

    def put_set(entry: dict) -> None:
        label = str(entry.get("label"))
        if label not in prev_sets:
            set_order.append(label)
        prev_sets[label] = entry

    manifest = {"generated": utcnow(), "pipeline_root": str(ctx.root), "sets": [], "notes": [
        "PDFs are written by `latexmk -pdf -interaction=nonstopmode -halt-on-error` for LaTeX "
        "roots (\\documentclass) and by the documented DOCX renderer chain (the docx-converter "
        "MCP tool first) for .docx documents.",
        "A compilation/conversion failure is a WARNING: it is recorded here and printed, and it "
        "never fails a stage, a round or a decision. prune never deletes this tree.",
    ]}
    if include_original:
        label = "original"
        docs = render_pdf_set(ctx, label, [(ctx.pristine, "", ())], out_root / label, previous)
        put_set({"label": label, "round": None, "version": None,
                 "note": f"the pre-conformed original ({ctx.pristine.name}/)",
                 "documents": docs})
        if not quiet and docs:
            _print_pdf_set(label, docs)
    for r in rounds:
        for vid in (versions if versions is not None else round_produced_ids(ctx, r)):
            if not is_fresh_vid(vid):
                continue
            srcs = fresh_package_sources(ctx, r, vid)
            if not any(s.is_dir() for s, _p, _e in srcs):
                continue
            label = f"r{r}_{vid}"
            docs = render_pdf_set(ctx, label, srcs, out_root / label, previous)
            put_set({"label": label, "round": r, "version": vid, "documents": docs})
            if not quiet and docs:
                _print_pdf_set(label, docs)
    manifest["sets"] = [prev_sets[k] for k in set_order]
    write_json_atomic(out_root / PDF_MANIFEST, manifest)
    write_text_atomic(out_root / "README.md", pdf_readme(manifest))
    return manifest


def _print_pdf_set(label: str, docs: list) -> None:
    for d in docs:
        if d.get("ok"):
            print(f"  [pdf] {label}: {d['rel']} -> {d['out']} ({d.get('tool')}"
                  + (f", {d['pages']} page(s)" if d.get("pages") else "") + ")")
        else:
            print(f"  [pdf] WARNING: {label}: {d['rel']} could not be rendered: "
                  f"{_md_cell(d.get('error'), 200)}")


def pdf_readme(manifest: dict) -> str:
    L = ["# Persistent PDF renders", "",
         f"Generated: {manifest['generated']}", "",
         "Every version's LaTeX roots are compiled with",
         "`latexmk -pdf -interaction=nonstopmode -halt-on-error` in a disposable copy of the",
         "package (so no build by-product ever lands in the corpus) and every `.docx` is",
         "converted through the documented renderer chain -- the `docx-converter` MCP tool",
         "first, then `docx2pdf.sh`, then LibreOffice. A failure is a WARNING, never a failed",
         "stage: the row says so and the run continues.", "",
         "`prune` never deletes this tree, so the renders outlive the pipeline run.", "",
         "| set | document | kind | tool | pages | result |", "|---|---|---|---|---|---|"]
    for s in manifest.get("sets") or []:
        if not isinstance(s, dict):
            continue
        for d in s.get("documents") or []:
            if not isinstance(d, dict):
                continue
            L.append(f"| {s.get('label')} | `{_md_cell(d.get('rel'), 80)}` | "
                     f"{d.get('kind')} | {_md_cell(d.get('tool') or '-')} | "
                     f"{d.get('pages') or '-'} | "
                     f"{'ok' if d.get('ok') else 'WARNING: ' + _md_cell(d.get('error'), 140)} |")
    L += ["", "## Notes", ""] + [f"- {n}" for n in manifest.get("notes") or []]
    L.append("")
    return "\n".join(L)


def pdf_summary(manifest: dict, rounds=None) -> None:
    """One-line summary of a PDF manifest (failures are warnings, never errors)."""
    def _round_int(value, default=None):
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            # `1e400` revives as inf; int(inf) raised OverflowError out of a
            # summary that promises to degrade, never raise (F10).
            return default

    # An EXPLICIT empty list means NO rounds (the documented contract of
    # run_pdf_conversion); collapsing it to None summarised every set (F024).
    rounds = (None if rounds is None
              else {r for r in (_round_int(x) for x in rounds) if r is not None})

    def _round_of(entry):
        return _round_int(entry.get("round") or 0, 0)

    # A stored/hand-edited set may omit `documents`, carry a non-numeric
    # `round`, or make `sets` a scalar; the summary is an audit aid and must
    # degrade to an empty set, never raise (F29).
    raw_sets = manifest.get("sets")
    if not isinstance(raw_sets, list):
        raw_sets = []
    sets = [s for s in raw_sets
            if isinstance(s, dict)
            and (rounds is None or _round_of(s) in rounds)]
    docs = [d for s in sets for d in (s.get("documents") or [])
            if isinstance(d, dict)]
    ok_n = sum(1 for d in docs if d.get("ok"))
    bad_n = len(docs) - ok_n
    root = Path(str(manifest.get("pipeline_root") or "."))
    print(f"[pdf] {ok_n} PDF(s) written"
          + (f", {bad_n} WARNING(S) (see {PDF_DIRNAME}/{PDF_MANIFEST})" if bad_n else "")
          + f" -> {PDF_DIRNAME}/")
    print(f"[pdf] manifest: {root / PDF_DIRNAME / PDF_MANIFEST}")
    print(f"[pdf] summary:  {root / PDF_DIRNAME / 'README.md'}")
