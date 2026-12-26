# -*- coding: utf-8 -*-
# Part 13/33 of the pipeline -- executed by the
# loader, in order, in the loader's own module globals. Imports and names
# defined by earlier parts are therefore in scope exactly as they were in
# the single-file source.
from __future__ import annotations

import zlib

# =====================================================================
# TRACKED CHANGES (REDLINES)
#
# Every candidate version gets a tracked-changes .docx for each of its sources:
#   from-base          the round's own starting document (runs/r<R>_a1/base/)
#   from-original      the pristine original (non-revised/)
#   from-setup-source  the directory passed to `setup --source` (when it still
#                      exists; otherwise this comparison is SKIPPED and the
#                      manifest says so)
# Pairs are matched like the document-set check (version-token-insensitive name
# plus content), so "manuscript-o.docx" -> "manuscript-p.docx" is one document.
# Tool chain: the docx-compare MCP tool (Word's own CompareDocuments engine,
# via the docxcompare.sh WSL/Git-Bash shim) -> python-redlines[docxodus] (via
# paper_redlines_adapter.py) -> docx-trackdiff ->
# --redline-cmd '<json argv with {base} {revised} {out}>' -> the built-in OOXML
# writer. Every attempt lands in redlines/manifest.json, so a file is never
# presented as a Word redline when it is not one.
# =====================================================================

REDLINE_DIRNAME = "redlines"
REDLINE_AUTHOR = "paper_refine_pipeline"
# The same deadline the subprocess backends use (`_run_redline_cmd`). The
# in-process docxodus engine gets it too, so a hung native call cannot block
# the redline/tracking pass and the whole run (F192).
INPROC_REDLINE_TIMEOUT = 900
# The python-redlines adapter ships in the repo root next to the orchestrator;
# `setup` copies it into the root with `paper_docx_format.py` so the tracking
# stage's second backend is available where the run actually executes. A root
# without it used to skip `python-redlines[docxodus]` silently and fall through
# to the weaker engines (see `redline_fidelity`).
REDLINE_ADAPTER_NAME = "paper_redlines_adapter.py"
REDLINE_TOOLS = ("auto", "docx-compare", "redlines", "docx-trackdiff", "builtin", "none")
# The backend NAME every manifest/README row uses for the Word-native compare.
REDLINE_COMPARE_BACKEND = "docx-compare (Word CompareDocuments via MCP)"


# The document kinds the difference-tracking pass covers. `.docx` goes through
# the redline chain (Word's own compare engine first), `.tex`/`.bib` through
# `latexdiff`; anything else is carried verbatim and never diffed.
TRACKABLE_EXTS = (".docx", ".tex", ".bib")


def list_track_files(sources: list, exts=TRACKABLE_EXTS, problems: list = None) -> list:
    """[{rel, path, key, digest, ext}] for the trackable files of one corpus view.

    `problems`, when a list, receives `{rel, error}` for every trackable file that
    could not be read: the caller records the real reason in its manifest instead
    of attributing the missing document to the OTHER side (F173).
    """
    out = []
    overrides = corpus_source_overrides(sources)
    for i, (src, prefix, excluded) in enumerate(sources):
        if not src.is_dir():
            continue
        for p in sorted(src.rglob("*")):
            # A symlinked candidate document is not package content: the
            # materializer refuses to copy it, and hashing/opening it here read
            # an outside file as a tracked manuscript (the 2026-10-28 audit's
            # F29).
            if p.is_symlink() or not p.is_file() or p.suffix.lower() not in exts \
                    or _is_aux_doc(p.name) or is_word_owner_name(p.name):
                continue
            rel = p.relative_to(src).as_posix()
            if excluded and excluded_corpus_component(rel, excluded):
                # The corpus identity excludes `work/` (and the other scratch
                # names) at ANY depth; testing only the first component tracked
                # `supp/work/scratch.docx` in a corpus that omits it.
                continue
            if is_evidence_rel(rel):
                # The EVIDENCE areas are read-only inputs, not submission
                # documents (see is_evidence_rel): a reviewer's report or a data
                # table is never tracked as a manuscript difference. The
                # candidate side reaches them through a directory SYMLINK, which
                # the walk does not follow, so without this filter every
                # evidence document would read as a base-only file.
                continue
            full = prefix + rel
            if full in overrides[i]:
                continue
            try:
                digest = sha256_file(p)
            except OSError as e:
                # A damaged/unreadable package document must not abort the whole
                # track/redline pass: skip it and record the gap.
                print(f"warning: skipped unreadable trackable file {p}: {e}",
                      file=sys.stderr)
                if problems is not None:
                    problems.append({"rel": full, "error": str(e)})
                continue
            out.append({"rel": full, "path": p, "key": _doc_key(full),
                        "digest": digest, "ext": p.suffix.lower()})
    return out


def match_track_pairs(base_sources: list, cand_sources: list, ext: str,
                      base_problems: list = None, cand_problems: list = None) -> tuple:
    """(pairs, unmatched_base, unmatched_candidate) -- 1:1, content-aware.

    Only documents of the SAME extension are ever paired: a `.docx` revision of
    a `.tex` source is a different document, not a tracked change.
    """
    # Pass the extension filter INTO the reader: the old call read/digested every
    # trackable file once per extension and appended the same unreadable error
    # each time, producing duplicate skip rows and repeated warnings (F052).
    base = list_track_files(base_sources, exts=(ext,), problems=base_problems)
    cand = list_track_files(cand_sources, exts=(ext,), problems=cand_problems)
    pool, used = list(enumerate(cand)), set()

    def take(match):
        for i, c in pool:
            if i not in used and match(c):
                used.add(i)
                return c
        return None

    pairs, unmatched = [], []
    for b in base:
        c = (take(lambda c, b=b: c["key"] == b["key"] and c["digest"] == b["digest"])
             or take(lambda c, b=b: c["key"] == b["key"])
             or take(lambda c, b=b: c["digest"] == b["digest"]))
        if c is None:
            unmatched.append(b["rel"])
            continue
        if c["key"] == b["key"] and c["digest"] == b["digest"]:
            basis = "same name + same bytes"
        elif c["key"] == b["key"]:
            basis = "same name (edited)"
        else:
            basis = "same content, other name"
        pairs.append({"base_rel": b["rel"], "base_path": b["path"],
                      "base_digest": b["digest"], "cand_digest": c["digest"],
                      "cand_rel": c["rel"], "cand_path": c["path"], "basis": basis})
    return pairs, unmatched, [c["rel"] for i, c in pool if i not in used]


def match_docx_pairs(base_sources: list, cand_sources: list,
                     base_problems: list = None, cand_problems: list = None) -> tuple:
    """(pairs, unmatched_base, unmatched_candidate) for `.docx` -- 1:1, content-aware."""
    return match_track_pairs(base_sources, cand_sources, ".docx",
                             base_problems=base_problems, cand_problems=cand_problems)


def redline_adapter_path() -> Path:
    """The python-redlines adapter shipped next to this script.

    `setup` copies it into the root with the other modules (see
    `REDLINE_ADAPTER_NAME`); a root created before that copy existed resolves a
    path that is not there, which is why the backend now also runs the
    engine IN PROCESS (`_redlines_inproc`) before giving up.
    """
    return Path(__file__).resolve().with_name(REDLINE_ADAPTER_NAME)


def _inproc_call_with_timeout(fn, timeout: int) -> tuple:
    """(value, error) for `fn()` run in a daemon worker, bounded by `timeout`.

    The in-process docxodus engine spawns its own .NET child; a hung engine
    used to block the redline pass, the tracking pass and the whole `run`
    forever, while every subprocess backend is bounded by
    `_run_redline_cmd(..., timeout=900)` and killed by process group. The
    worker thread gives this backend the same deadline. A timed-out call is
    abandoned (daemon, so interpreter shutdown does not wait for it) and
    reported as a failed attempt; the caller then falls through to the next
    backend instead of hanging.
    """
    box = {}

    def run() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:                              # noqa: BLE001
            box["error"] = exc

    worker = threading.Thread(target=run, name="redline-engine", daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return None, f"timeout after {timeout}s"
    return box.get("value"), box.get("error")


def _redlines_inproc(base: Path, revised: Path, out: Path) -> dict:
    """Run `python-redlines` in THIS process, but in a bounded daemon worker.

    The docxodus engine extracts a binary lazily; a read-only user cache (a
    sandboxed home) makes the first call fail, so the engine is retried against
    a writable temp cache -- the same two-step the adapter performs, minus the
    file-path dependency that silently skipped this backend on every root.
    Every engine call carries a deadline (the subprocess backends' 900 s); a
    timeout is a failed attempt, never an unbounded hang.
    """
    try:
        import python_redlines as mod                             # noqa: PLC0415
    except Exception as e:                                        # noqa: BLE001
        # An optional dependency that is PRESENT but broken (raises
        # RuntimeError/SyntaxError/OSError at import) is a failed backend like
        # an absent one; redline_one_pair's contract is that it never raises, so
        # the caller can fall through to the next backend (F37).
        return {"backend": "python-redlines[docxodus]", "ok": False, "rc": None,
                "detail": f"python-redlines is not importable: {e}"}
    attempts = []
    for eng_name in ("DocxodusEngine", "XmlPowerToolsEngine"):
        cls = getattr(mod, eng_name, None)
        if cls is None:
            continue
        tmp_cache = None
        timed_out = False
        for use_tmp in (False, True):
            if use_tmp and tmp_cache is None:
                try:
                    tmp_cache = tempfile.mkdtemp(prefix="paper-redlines-")
                except OSError as e:
                    attempts.append(f"{eng_name}: cannot create a temp cache: {e}")
                    continue

            def call(cls=cls, use_tmp=use_tmp, tmp_cache=tmp_cache):
                engine = cls(tmp_cache) if use_tmp else cls()
                return engine.run_redline(REDLINE_AUTHOR, str(base), str(revised))

            payload, error = _inproc_call_with_timeout(call, INPROC_REDLINE_TIMEOUT)
            if isinstance(error, str):
                # The timeout sentinel: do not retry the same hung engine with a
                # writable cache (that would double the deadline), and do not
                # rmtree a cache the abandoned worker may still be reading.
                attempts.append(f"{eng_name}: {error}")
                timed_out = True
                break
            if error is not None:
                attempts.append(f"{eng_name}: {type(error).__name__}: {error}")
                continue
            # A python-redlines version/shape mismatch that returns None or a
            # 2-tuple used to raise out of this unpack, skipping the documented
            # adapter/CLI fallback. Accept only the documented 3-tuple and
            # record the mismatch as a failed attempt instead.
            if not (isinstance(payload, (tuple, list)) and len(payload) == 3):
                attempts.append(
                    f"{eng_name}: run_redline returned an unusable payload "
                    f"({type(payload).__name__} of length "
                    f"{len(payload) if isinstance(payload, (tuple, list)) else 'n/a'})")
                continue
            data, _stdout, _stderr = payload
            if data:
                # The documented payload shape permits a TEXT document; the
                # adapter encodes a str before its binary write. Writing the
                # str directly raised TypeError, which escaped this function
                # (documented never to raise) and skipped the fallback chain.
                _data = data.encode("utf-8") if isinstance(data, str) else data
                try:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    # Write through the reserved descriptor and rename: the
                    # cleared OUT pathname could have been re-linked before this
                    # write, landing the bytes outside the root (F38).
                    _atomic_write_bytes(tmp_path_for(out), out,
                                        lambda f, _data=_data: f.write(_data),
                                        binary=True)
                except (OSError, TypeError) as e:
                    attempts.append(f"{eng_name}: cannot write {out}: {e}")
                    continue
                if tmp_cache:
                    shutil.rmtree(tmp_cache, ignore_errors=True)
                return {"backend": "python-redlines[docxodus]", "cmd": ["in-process", eng_name],
                        "rc": 0, "ok": True,
                        "detail": f"python-redlines:{eng_name}.run_redline (in process, "
                                  f"bounded worker)"}
        if tmp_cache and not timed_out:
            shutil.rmtree(tmp_cache, ignore_errors=True)
    return {"backend": "python-redlines[docxodus]", "ok": False, "rc": None,
            "detail": "; ".join(attempts)[:300] or "no supported engine class"}


def _argv_from_template(template: list, base: Path, revised: Path, out: Path) -> list:
    subs = {"{base}": str(base), "{revised}": str(revised), "{out}": str(out),
            "{base_name}": base.name, "{revised_name}": revised.name,
            "{out_name}": out.name}
    # ONE substitution pass over the ORIGINAL token. Re-scanning each already
    # substituted value replaced braces that legitimately came from a file NAME
    # (`manuscript-{out}.docx`) and corrupted the backend argv (F52).
    pattern = re.compile(r"\{(?:base|revised|out|base_name|revised_name|out_name)\}")
    # A non-string element used to reach pattern.sub() and raise TypeError out
    # of redline_one_pair, which is documented never to raise (F34).
    return [pattern.sub(lambda m: subs[m.group(0)], str(tok)) for tok in template]


def _redline_popen_kwargs() -> dict:
    """Run a backend in its OWN process group so a timeout can kill its helpers.

    Word/PowerShell wrappers spawn grandchildren that keep the output file open
    after the direct child is killed; `subprocess.run(timeout=...)` kills only
    the direct child.
    """
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_redline_tree(proc) -> None:
    """Kill the timed-out backend AND every process it spawned."""
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):           # noqa: PERF203
            pass
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError):   # noqa: PERF203
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _run_redline_cmd(argv: list, out: Path, timeout: int = 900) -> dict:
    try:
        # `run_bounded` drains both streams through capped reader threads and
        # kills the whole process GROUP the moment the cap is crossed. The old
        # temp-file capture grew without limit until the child exited and only
        # checked the budget afterwards, so a flood filled the disk first
        # (F58; p18's helper carries the same fix).
        rc, out_bytes, err_bytes = run_bounded([str(a) for a in argv],
                                               timeout=timeout)
        so = (out_bytes or b"").decode("utf-8", "replace").strip()
        err = (err_bytes or b"").decode("utf-8", "replace").strip()
    except subprocess.TimeoutExpired:
        rc, err, so = None, f"timeout after {timeout}s", ""
    except ToolOutputOverBudget:
        rc, err, so = None, (f"backend output over the {MAX_TOOL_OUTPUT_BYTES}-byte "
                             f"budget; refusing it"), ""
    except FileNotFoundError as e:                              # noqa: BLE001
        rc, err, so = None, f"not found: {e}", ""
    except OSError as e:                                        # noqa: BLE001
        rc, err, so = None, f"exec error: {e}", ""
    ok = bool(rc == 0 and out.is_file() and out.stat().st_size > 0)
    ooxml_ok, ooxml_detail = (False, "no output file")
    if ok:
        ooxml_ok, ooxml_detail = docx_is_readable(out)
        ok = ooxml_ok
    detail = (so or err or ooxml_detail)[:300]
    if rc == 0 and not ooxml_ok and out.is_file():
        detail = f"output is not a readable tracked-changes .docx: {ooxml_detail}"
    return {"cmd": [str(a) for a in argv], "rc": rc, "ok": ok, "detail": detail,
            "validated_ooxml": ooxml_ok}


def docx_is_readable(path: Path) -> tuple:
    """(ok, detail): the file is an OOXML package with a parseable document body.

    A tracked-changes deliverable is only ever announced as produced after this
    check: a backend that exits 0 while writing a text file, a truncated zip or a
    marker file must not be reported to the human gate as a redline.
    """
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            # A bare `word/document.xml` entry is a zip, not an OPC package.
            # The minimal required part is the content-type manifest, and it
            # must actually declare the main document part. (The full three-part
            # OPC set would also reject the deliberately minimal fixtures the
            # redline backends are tested with; this is the smallest check that
            # rejects the reported one-entry zip.)
            if "[Content_Types].xml" not in names:
                # A bare `word/document.xml` zip is a zip, not an OOXML package.
                # (Minimal test fixtures may carry an empty <Types/>, so the
                # manifest's PRESENCE is the contract enforced here.)
                return False, "not an OOXML package: missing [Content_Types].xml"
            xml = _docx_xml_part(z, "word/document.xml")
        if xml is None:
            return False, "word/document.xml is over the size/entity budget"
        ET.fromstring(xml)
        return True, "readable OOXML (word/document.xml parses)"
    except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError, RuntimeError,
            NotImplementedError, ValueError, LookupError, zlib.error,
            EOFError) as e:
        # ET.fromstring raises ValueError for an unsupported declared encoding
        # (UTF-32) and LookupError for an unknown one; both escaped the
        # documented `(ok, detail)` contract and aborted every backend's
        # validation (F51). `zipfile` raises zlib.error/EOFError while inflating
        # a corrupt/truncated member, which escaped the never-raises contract
        # too.
        return False, f"{type(e).__name__}: {str(e)[:160]}"


WORDML_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _w(tag: str) -> str:
    return f"{{{WORDML_NS}}}{tag}"


MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"


def _root_start_tag(text: str, limit: int = 6000) -> str:
    """The document element's own start tag (or a bounded prefix).

    Namespace declarations live on the ROOT element, which a long prolog --
    comments, processing instructions, a DOCTYPE -- can push past a fixed byte
    prefix. Reading the root tag itself finds them wherever it starts, and it
    accepts both legal attribute quote styles (`xmlns:w14='...'`).

    Prolog comments, processing instructions, CDATA sections and the DOCTYPE are
    skipped (a `<name>` inside them is not the document element), and the start
    tag ends at the first `>` OUTSIDE a quoted attribute value.
    """
    text = text or ""
    i, n = 0, len(text)
    while i < n:
        lt = text.find("<", i)
        if lt == -1:
            break
        if text.startswith("<!--", lt):
            end, close_len = text.find("-->", lt + 4), 3
        elif text.startswith("<![CDATA[", lt):
            end, close_len = text.find("]]>", lt + 9), 3
        elif text.startswith("<?", lt):
            end, close_len = text.find("?>", lt + 2), 2
        elif text.startswith("<!", lt):
            # DOCTYPE / markup declaration: skip it, respecting a quoted value
            # and the internal subset's `[ ... ]` so its `>` ends the scan.
            j, depth, quote = lt + 2, 0, ""
            while j < n:
                ch = text[j]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in "\"'":
                    quote = ch
                elif ch == "[":
                    depth += 1
                elif ch == "]":
                    depth = max(0, depth - 1)
                elif ch == ">" and depth == 0:
                    j += 1
                    break
                j += 1
            i = j
            continue
        else:
            m = re.match(r"<([A-Za-z_][\w:.-]*)(?=[\s/>])", text[lt:])
            if not m:
                i = lt + 1
                continue
            j, quote = lt + 1 + len(m.group(1)), ""
            while j < n:
                ch = text[j]
                if quote:
                    if ch == quote:
                        quote = ""
                elif ch in "\"'":
                    quote = ch
                elif ch == ">":
                    return text[lt:j + 1]
                j += 1
            return text[lt:]
        if end == -1:
            break
        i = end + close_len
    return text[:limit]


def _namespace_declarations(text: str) -> dict:
    """{prefix: uri} for every `xmlns:prefix` declaration in `text`."""
    out = {}
    for m in re.finditer(r"xmlns:([A-Za-z_][A-Za-z0-9_.-]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')",
                         text or ""):
        out[m.group(1)] = m.group(2) if m.group(2) is not None else m.group(3)
    return out


def _serialize_document(root, raw: bytes) -> bytes:
    """Serialise `root`, restoring the xmlns declarations ElementTree dropped.

    ElementTree keeps no xmlns:* declaration that no element or attribute uses,
    but it keeps the mc:Ignorable ATTRIBUTE VALUE verbatim. The result then names
    prefixes that are no longer declared anywhere -- a Markup Compatibility
    violation Word answers with "unreadable content"/repair -- while
    `docx_is_readable` still passes it (the package parses fine). Re-add only the
    declarations this serialisation actually lost, so nothing is declared twice.
    """
    out = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    wanted = (root.get("{%s}Ignorable" % MC_NS) or "").split()
    # A prefix may be named ONLY by mc:Choice/@Requires: ElementTree drops its
    # declaration just the same, and the serialized part then names an
    # undeclared prefix (F33).
    for _choice in root.iter("{%s}Choice" % MC_NS):
        wanted.extend((_choice.get("Requires") or "").split())
    if not wanted:
        return out
    head = _root_start_tag(out.decode("utf-8", "replace"))
    missing = [p for p in dict.fromkeys(wanted) if ("xmlns:%s=" % p) not in head]
    if not missing:
        return out
    declared = _namespace_declarations(
        _root_start_tag(_decode_ooxml_xml(raw)[0]))
    for prefix in missing:
        uri = declared.get(prefix)
        if uri:
            root.set("xmlns:%s" % prefix, uri)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


def _docx_root(path: Path):
    with zipfile.ZipFile(path) as z:
        raw = _docx_xml_part(z, "word/document.xml")
    if raw is None:
        raise OSError("word/document.xml is over the size/entity budget")
    # A valid UTF-16LE+BOM document.xml decoded as UTF-8 yields NUL bytes and
    # no declarations, so ElementTree dropped an unused xmlns:w14 while
    # mc:Ignorable still named it. Use the same codec-aware decoder as the
    # other OOXML parts (F33).
    for prefix, uri in _namespace_declarations(
            _root_start_tag(_decode_ooxml_xml(raw)[0])).items():
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass
    return raw, ET.fromstring(raw)


def _para_text(p) -> str:
    return "".join(t.text or "" for t in p.iter(_w("t")))


def _view_tokens(el, accept=None) -> list:
    """The visible content of `el` as merged text / canonical-mark tokens.

    `accept=True` is the accept-all view (drop `w:del`, unwrap `w:ins`);
    `accept=False` is reject-all; None reads the element as stored. Used to
    PROVE the piecewise writer's contract instead of assuming it: a mark that
    landed in the wrong op still reproduces its own side's text but not the
    other's, so the comparison catches the loss.
    """
    out = []
    for ch in el:
        tag = ch.tag.rsplit("}", 1)[-1]
        if tag == "pPr":
            continue
        if tag == "ins" and accept is False:
            continue
        if tag == "del" and accept is True:
            continue
        if tag in ("ins", "del"):
            out.extend(_view_tokens(ch, accept))
            continue
        if tag == "r":
            for g in ch:
                gtag = g.tag.rsplit("}", 1)[-1]
                if gtag == "rPr":
                    continue
                if gtag in ("t", "delText"):
                    out.append(g.text or "")
                else:
                    out.append(("mark", re.sub(r">\s+<", "><",
                                               ET.tostring(g, encoding="unicode"))))
            continue
        if tag in ("t", "delText"):
            out.append(ch.text or "")
            continue
        sub = _view_tokens(ch, accept)
        out.extend(sub if sub else
                   [("mark", re.sub(r">\s+<", "><", ET.tostring(ch, encoding="unicode")))])
    merged = []
    for token in out:
        if isinstance(token, str) and merged and isinstance(merged[-1], str):
            merged[-1] += token
        elif token not in ("",):
            merged.append(token)
    return merged


def _redline_views_hold(new_p, bp, rp) -> bool:
    """True when accept-all/reject-all reproduce the revised/base paragraph."""
    for accept, source in ((True, rp), (False, bp)):
        if _view_tokens(new_p, accept) != _view_tokens(source):
            return False
    return True


def _track_change(tag: str, counter: list, ts: str):
    el = ET.Element(_w(tag))
    counter[0] += 1
    el.set(_w("id"), str(counter[0]))
    el.set(_w("author"), REDLINE_AUTHOR)
    el.set(_w("date"), ts)
    return el


def _mark_paragraph(ppr, tag: str, counter: list, ts: str) -> None:
    """Mark the PARAGRAPH MARK as inserted/deleted (`w:pPr/w:rPr/w:ins|del`).

    Wrapping only the runs leaves the paragraph mark live: accept-all keeps an
    empty paragraph where a deleted one was, and reject-all keeps an empty
    paragraph where an inserted one was.
    """
    rpr = ppr.find(_w("rPr"))
    if rpr is None:
        rpr = ET.SubElement(ppr, _w("rPr"))
    for existing in rpr.findall(_w(tag)):
        rpr.remove(existing)
    # CT_ParaRPr orders w:ins BEFORE w:del. Inserting at 0 always produced
    # `[w:del, w:ins]` when the base paragraph mark already carried w:ins,
    # which is schema-invalid (F067).
    _new = _track_change(tag, counter, ts)
    if tag == "del":
        _idx = 0
        while _idx < len(rpr) and rpr[_idx].tag == _w("ins"):
            _idx += 1
        rpr.insert(_idx, _new)
    else:
        rpr.insert(0, _new)


def _wrap_para(p, tag: str, del_text: bool, counter: list, ts: str):
    """Copy one paragraph, wrapping its run content in w:ins / w:del."""
    new_p = ET.Element(_w("p"))
    pr = p.find(_w("pPr"))
    new_pr = copy.deepcopy(pr) if pr is not None else ET.Element(_w("pPr"))
    _mark_paragraph(new_pr, tag, counter, ts)
    new_p.append(new_pr)
    tc = _track_change(tag, counter, ts)
    for child in list(p):
        if child is not pr:
            tc.append(copy.deepcopy(child))
    if del_text:
        for t in tc.iter(_w("t")):
            t.tag = _w("delText")
    new_p.append(tc)
    return new_p


def _para_atoms(p) -> list:
    """[{kind, text, element, rpr, split}] of one paragraph, in document order.

    kind "text": `text` is the run's text, `element` its source element (a run
    or an opaque container such as a hyperlink), `rpr` its own rPr XML, `split`
    True when the writer may cut the text at a character boundary. kind "mark":
    `text` is the XML of an inline element with no text of its own (a SOFT LINE
    BREAK, a tab, a field char, a drawing). "".join(text) is the paragraph text.
    """
    atoms = []
    for ch in list(p):
        if ch.tag == _w("pPr"):
            continue
        if ch.tag == _w("r"):
            rpr_xml = None
            simple = all(g.tag in (_w("rPr"), _w("t"), _w("br"), _w("cr"), _w("tab"),
                                   _w("lastRenderedPageBreak"), _w("noBreakHyphen"),
                                   _w("softHyphen")) for g in ch)
            if not simple:
                # A run carrying something the writer must not split
                # (fldChar/instrText/drawing): keep the WHOLE run.
                atoms.append({"kind": "mark", "text": ET.tostring(ch).decode(),
                              "element": None, "rpr": None, "split": True})
                continue
            for g in list(ch):
                if g.tag == _w("rPr"):
                    rpr_xml = ET.tostring(g).decode()
                elif g.tag == _w("t"):
                    atoms.append({"kind": "text", "text": g.text or "", "element": ch,
                                  "rpr": rpr_xml, "split": True})
                else:
                    mark = ("<w:r>" + (rpr_xml or "") + ET.tostring(g).decode() + "</w:r>")
                    atoms.append({"kind": "mark", "text": mark, "element": None,
                                  "rpr": None, "split": True})
        else:
            text = "".join(t.text or "" for t in ch.iter(_w("t")))
            if text:
                atoms.append({"kind": "text", "text": text, "element": ch,
                              "rpr": None, "split": False})
            else:
                atoms.append({"kind": "mark", "text": ET.tostring(ch).decode(),
                              "element": None, "rpr": None, "split": True})
    return atoms


def _atoms_digest(atoms: list):
    """(text, spans, marks) of an atom list; spans are [start, end, atom]."""
    text, spans, marks, pos = [], [], [], 0
    for atom in atoms:
        if atom["kind"] == "text":
            spans.append([pos, pos + len(atom["text"]), atom])
            text.append(atom["text"])
            pos += len(atom["text"])
        else:
            marks.append([pos, atom])
    return "".join(text), spans, marks


class _ReplaceFallback(Exception):
    """The paragraph cannot be rewritten piecewise: use whole-paragraph markup."""


_RPR_RSID_RE = re.compile(r'\s(?:[A-Za-z0-9_]+:)?rsid[A-Za-z]*="[^"]*"')


def _rpr_signature(atom) -> str:
    """A run's formatting, ignoring per-save rsid bookkeeping."""
    return _RPR_RSID_RE.sub("", str((atom or {}).get("rpr") or ""))


def _container_signature(atom) -> str:
    """The non-run container's identity (a hyperlink's r:id, a control's tag).

    Equal-range emission compares only per-character run formatting today, so
    a hyperlink whose TARGET changed under unchanged text was copied verbatim
    with no ins/del (F085). Serializing the container (rsid bookkeeping
    stripped) makes that difference visible to the equal-range fallback.
    """
    element = (atom or {}).get("element")
    if element is None or element.tag == _w("r"):
        return ""
    return _RPR_RSID_RE.sub("", ET.tostring(element, encoding="unicode"))


def _char_rpr_signature(spans: list, start: int, end: int):
    """Per-character rPr of `text[start:end]`, or None when a gap exists."""
    sig, pos = [], start
    while pos < end:
        span = next((sp for sp in spans if sp[0] <= pos < sp[1]), None)
        if span is None:
            return None
        count = min(end, span[1]) - pos
        value = _rpr_signature(span[2]) + _container_signature(span[2])
        sig.extend([value] * count)
        pos += count
    return sig


def _emit_text(out: list, text: str, spans: list, marks: list, start: int, end: int,
               mode: str, counter: list, ts: str) -> None:
    """Append `text[start:end]` to `out`, as tracked changes of `mode`.

    Text pieces are cut at the stream's own run boundaries, and the marks (soft
    line breaks, tabs, field chars) are interleaved at their OWN offsets: a
    SHIFT+ENTER break must stay between the same two words in the redline as in
    the paragraph it came from. A mark inside a deleted piece is a deleted
    break (`<w:delText>` conversion included); a container the stream may not
    split (`atom["split"]` False) only travels whole, else the paragraph falls
    back to whole-paragraph markup.
    """
    if end <= start:
        return

    def text_pieces(s: int, e: int) -> list:
        pieces, pos = [], s
        while pos < e:
            span = next((sp for sp in spans if sp[0] <= pos < sp[1]), None)
            if span is None:
                raise _ReplaceFallback()
            atom = span[2]
            stop = min(e, span[1])
            whole = (pos == span[0] and stop == span[1])
            if not atom["split"] and not whole:
                raise _ReplaceFallback()
            if whole and not atom["split"] and atom["element"] is not None:
                pieces.append(("element", atom["element"]))
            else:
                run = ET.Element(_w("r"))
                if atom["rpr"]:
                    run.append(ET.fromstring(atom["rpr"]))
                t = ET.SubElement(run, _w("delText") if mode == "del" else _w("t"))
                piece_text = text[pos:stop]
                if piece_text[:1].isspace() or piece_text[-1:].isspace():
                    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                t.text = piece_text
                pieces.append(("run", run))
            pos = stop
        return pieces

    def mark_elements(atom) -> list:
        try:
            parsed = ET.fromstring(f'<w:wrap xmlns:w="{WORDML_NS}">'
                                   f'{atom["text"]}</w:wrap>')
        except ET.ParseError:
            return []
        children = [copy.deepcopy(c) for c in list(parsed)]
        if mode == "del":
            for child in children:
                for t in child.iter(_w("t")):
                    t.tag = _w("delText")
        return children

    events = []                                    # ("text", pieces) | ("mark", atom)
    pos = start
    # A mark at the paragraph's FINAL offset (a trailing soft line break) is
    # part of this range: `< end` dropped it, and accepting the redline then did
    # not reproduce the revised paragraph. Boundary marks between two ops are
    # still emitted by exactly one side (the later op's `start`).
    for at, atom in sorted([(a, m) for a, m in marks
                            if start <= a < end
                            or (a == end and end == len(text) and start < end)],
                           key=lambda pair: pair[0]):
        if at > pos:
            events.append(("text", text_pieces(pos, at)))
            pos = at
        events.append(("mark", atom))
    if pos < end:
        events.append(("text", text_pieces(pos, end)))

    if mode == "eq":
        for kind, payload in events:
            if kind == "mark":
                out.extend(mark_elements(payload))
                continue
            for piece_kind, value in payload:
                out.append(copy.deepcopy(value) if piece_kind == "element" else value)
        return
    wrapper = _track_change("del" if mode == "del" else "ins", counter, ts)
    for kind, payload in events:
        if kind == "mark":
            for element in mark_elements(payload):
                wrapper.append(element)
            continue
        for piece_kind, value in payload:
            if piece_kind != "element":
                wrapper.append(value)
                continue
            element = copy.deepcopy(value)
            if mode == "del":
                for t in element.iter(_w("t")):
                    t.tag = _w("delText")
            wrapper.append(element)
    out.append(wrapper)


_PPr_VOLATILE_RE = re.compile(
    rb"\s(?:[A-Za-z0-9_]+:)?(?:rsid[A-Za-z]*|paraId|textId|durableId)=\"[^\"]*\"")


def _ppr_bytes(el) -> bytes:
    """Serialised `w:pPr` without per-save bookkeeping attributes."""
    if el is None:
        return b""
    cp = copy.deepcopy(el)
    cp.tail = None
    return _PPr_VOLATILE_RE.sub(b"", ET.tostring(cp))


def _para_content_bytes(p) -> bytes:
    """A paragraph's non-`w:pPr` children, volatile ids stripped."""
    cp = copy.deepcopy(p)
    cp.tail = None
    for pr in cp.findall(_w("pPr")):
        cp.remove(pr)
    return _PPr_VOLATILE_RE.sub(b"", ET.tostring(cp))


def _ppr_only_change(bp, rp) -> bool:
    """True when the ONLY paragraph difference is its mark (`w:pPr`)."""
    return (_ppr_bytes(bp.find(_w("pPr"))) != _ppr_bytes(rp.find(_w("pPr")))
            and _para_content_bytes(bp) == _para_content_bytes(rp))


def _para_child_ppr_bytes(p, tag: str) -> bytes:
    """The bytes of one `w:pPr` child (a section break, paragraph-mark rPr)."""
    ppr = p.find(_w("pPr"))
    return _ppr_bytes(ppr.find(_w(tag))) if ppr is not None else b""


def _pPr_for(bp, rp, counter: list, ts: str):
    """The revised `w:pPr`, carrying a `w:pPrChange` when the mark changed.

    Copying the revised pPr without the change record made a paragraph-mark
    edit (heading level, list numbering) impossible to reject: both accept-all
    and reject-all produced the revised style (F252). `w:pPrChange` is the
    OOXML representation Word writes for exactly this change.
    """
    rp_pr = rp.find(_w("pPr"))
    bp_pr = bp.find(_w("pPr"))
    if rp_pr is None and bp_pr is None:
        return None
    # The LIVE pPr is the REVISED one; when the revision removed the pPr
    # entirely the live form is an EMPTY pPr. Falling back to the base pPr here
    # compared a copy of the base with the base, emitted no w:pPrChange and
    # resurrected a style the revision had deleted: accept-all kept the heading
    # (F014).
    pr = copy.deepcopy(rp_pr) if rp_pr is not None else ET.Element(_w("pPr"))
    old = bp_pr
    if _ppr_bytes(rp_pr) != _ppr_bytes(old):
        for existing in pr.findall(_w("pPrChange")):
            pr.remove(existing)

        def _local(el):
            return str(el.tag).rsplit("}", 1)[-1]

        def _put_before(element, tags):
            """Insert in CT_PPr order: base children, then rPr, sectPr, pPrChange."""
            index = len(pr)
            for i, child in enumerate(list(pr)):
                if _local(child) in tags:
                    index = i
                    break
            pr.insert(index, element)

        def _recorded_change(tag, container, old_element):
            change = _track_change(tag, counter, ts)
            recorded = ET.SubElement(change, _w(container))
            if old_element is not None:
                for child in list(old_element):
                    if _local(child) == tag:
                        continue
                    recorded.append(copy.deepcopy(child))
            return change

        # A paragraph-mark rPr difference is represented by w:rPrChange inside
        # the LIVE w:rPr, not inside CT_PPrChange's CT_PPrBase: the old code
        # dropped rPr there and wrote an EMPTY pPrChange, so rejecting the
        # redline silently lost the old paragraph-mark formatting.
        new_rpr = pr.find(_w("rPr"))
        old_rpr = old.find(_w("rPr")) if old is not None else None
        if _ppr_bytes(new_rpr) != _ppr_bytes(old_rpr):
            if new_rpr is None:
                new_rpr = ET.Element(_w("rPr"))
                _put_before(new_rpr, ("sectPr", "pPrChange"))
            for existing in new_rpr.findall(_w("rPrChange")):
                new_rpr.remove(existing)
            new_rpr.append(_recorded_change("rPrChange", "rPr", old_rpr))

        # Section properties carried by the paragraph mark use the same
        # representation: w:sectPrChange inside the LIVE w:sectPr.
        new_sect = pr.find(_w("sectPr"))
        old_sect = old.find(_w("sectPr")) if old is not None else None
        if _ppr_bytes(new_sect) != _ppr_bytes(old_sect):
            if new_sect is None:
                new_sect = ET.Element(_w("sectPr"))
                _put_before(new_sect, ("pPrChange",))
            for existing in new_sect.findall(_w("sectPrChange")):
                new_sect.remove(existing)
            new_sect.append(_recorded_change("sectPrChange", "sectPr", old_sect))

        # CT_PPrChange records only the CT_PPrBase children; never emit an
        # empty <w:pPrChange><w:pPr/></w:pPrChange>.
        old_base = ET.Element(_w("pPr"))
        if old is not None:
            for child in list(old):
                if _local(child) not in ("rPr", "sectPr", "pPrChange"):
                    old_base.append(copy.deepcopy(child))
        new_base = ET.Element(_w("pPr"))
        for child in list(pr):
            if _local(child) not in ("rPr", "sectPr", "pPrChange"):
                new_base.append(copy.deepcopy(child))
        if _ppr_bytes(new_base) != _ppr_bytes(old_base):
            change = _track_change("pPrChange", counter, ts)
            old_pr = ET.SubElement(change, _w("pPr"))
            for child in list(old_base):
                old_pr.append(copy.deepcopy(child))
            pr.append(change)
    return pr


def _replace_para(bp, rp, counter: list, ts: str):
    """Word-level tracked changes inside one changed paragraph.

    The diff is walked OP BY OP (equal / insert / delete / replace), so the
    tracked-changes document keeps both contracts Word readers rely on:
    ACCEPTING every change reproduces the revised paragraph, and REJECTING every
    change reproduces the base paragraph. Every run's own rPr rides with its
    text, and the non-text inline elements (a SOFT LINE BREAK from SHIFT+ENTER,
    a tab, a Zotero field char) keep their places in both streams -- the old
    writer rebuilt the paragraph from plain text and silently dropped them (the
    2026-10-14 NeoHetero redline's correspondence block lost both of its soft
    line breaks and read as one line).

    A paragraph the walk cannot split piecewise (an opaque hyperlink/field
    container whose text takes part in a change, an unwalkable structure) falls
    back to WHOLE-PARAGRAPH markup: the base paragraph deleted and the revised
    paragraph inserted with its own XML, so nothing inside it is lost either.
    """
    try:
        base_text, base_spans, base_marks = _atoms_digest(_para_atoms(bp))
        rev_text, rev_spans, rev_marks = _atoms_digest(_para_atoms(rp))
    except (ET.ParseError, RecursionError):
        return _whole_paragraph_change(bp, rp, counter, ts)
    if base_text != _para_text(bp) or rev_text != _para_text(rp):
        return _whole_paragraph_change(bp, rp, counter, ts)
    # The piecewise walk renders the equal ranges from the REVISED stream only,
    # so a mark that exists only in the BASE (soft break/tab/field/drawing) was
    # dropped and a revised-only mark was emitted with no w:ins. When the two
    # mark inventories differ, use whole-paragraph markup: both streams then
    # carry every mark inside their own del/ins (F249).
    if sorted(str(a.get("text") or "") for _p, a in base_marks) != \
            sorted(str(a.get("text") or "") for _p, a in rev_marks):
        return _whole_paragraph_change(bp, rp, counter, ts)
    # When ONE side has no text at all, the piecewise walk renders only the
    # other side's ops, so the empty side's marks (a live soft break/tab) are
    # emitted nowhere while the mark inventories still match: accepting a pure
    # insertion lost the revised break, rejecting a pure deletion lost the
    # base's (F099). The whole-paragraph fallback carries both streams.
    if (not base_text.strip()) != (not rev_text.strip()) and (base_marks or rev_marks):
        return _whole_paragraph_change(bp, rp, counter, ts)

    # Token offsets must be the offsets in the FULL paragraph. `\S+\s*`
    # drops a paragraph's leading whitespace, so the cumulative-length offsets
    # below started at 0 and every later slice was shifted by that prefix:
    # accepting "  Hello world" -> "  Hello there" produced "  Hello the".
    def _tokens(text: str) -> list:
        toks = [(m.start(), m.end(), m.group(0))
                for m in re.finditer(r"\S+\s*", text)]
        # `\S+\s*` drops leading whitespace, so a leading-space-only edit was
        # outside every token range and could neither be marked nor rejected.
        # Emit the prefix as its own atom.
        lead = re.match(r"\s*", text).group(0)
        if lead:
            toks.insert(0, (0, len(lead), lead))
        return toks

    base_tok = _tokens(base_text)
    rev_tok = _tokens(rev_text)
    base_words = [t[2] for t in base_tok]
    rev_words = [t[2] for t in rev_tok]
    base_off = [t[0] for t in base_tok] + [len(base_text)]
    rev_off = [t[0] for t in rev_tok] + [len(rev_text)]

    out = []
    try:
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
                None, base_words, rev_words, autojunk=False).get_opcodes():
            if tag == "equal":
                # Equal words emitted from the revised stream carried the
                # revised rPr with no change record, so reject-all restored
                # the base TEXT but kept the revised FORMATTING (F61). When the
                # two streams disagree on an equal range's run formatting,
                # fall back to paragraph-level del+ins, which preserves both
                # sides' formatting.
                if (_char_rpr_signature(base_spans, base_off[i1], base_off[i2])
                        != _char_rpr_signature(rev_spans, rev_off[j1], rev_off[j2])):
                    raise _ReplaceFallback()
                _emit_text(out, rev_text, rev_spans, rev_marks,
                           rev_off[j1], rev_off[j2], "eq", counter, ts)
            elif tag == "insert":
                _emit_text(out, rev_text, rev_spans, rev_marks,
                           rev_off[j1], rev_off[j2], "ins", counter, ts)
            elif tag == "delete":
                _emit_text(out, base_text, base_spans, base_marks,
                           base_off[i1], base_off[i2], "del", counter, ts)
            else:
                _emit_text(out, base_text, base_spans, base_marks,
                           base_off[i1], base_off[i2], "del", counter, ts)
                _emit_text(out, rev_text, rev_spans, rev_marks,
                           rev_off[j1], rev_off[j2], "ins", counter, ts)
    except (_ReplaceFallback, ET.ParseError, RecursionError):
        return _whole_paragraph_change(bp, rp, counter, ts)

    new_p = ET.Element(_w("p"))
    pr = _pPr_for(bp, rp, counter, ts)
    if pr is not None:
        new_p.append(pr)
    for element in out:
        new_p.append(element)
    # Prove the contract on the bytes just built. Source paragraphs that carry
    # their own tracked changes are left to the existing op walk (their base/
    # revised views are revision-dependent); a plain pair with non-text marks
    # must round-trip through BOTH accept-all and reject-all, or it uses the
    # lossless whole-paragraph fallback (F099).
    if (base_marks or rev_marks) and not any(
            e.tag in (_w("ins"), _w("del")) for e in [*bp.iter(), *rp.iter()]) \
            and not _redline_views_hold(new_p, bp, rp):
        return _whole_paragraph_change(bp, rp, counter, ts)
    return new_p


def _whole_paragraph_change(bp, rp, counter: list, ts: str):
    """The fallback: the base paragraph deleted, the revised one inserted AS IS.

    Nothing inside the revised paragraph is rebuilt from text, so every soft
    line break, tab, field and drawing survives; the markup is paragraph-level
    (and the attempt log records that), never lossy.
    """
    wrapper = ET.Element(_w("p"))
    pr = _pPr_for(bp, rp, counter, ts)
    if pr is not None:
        wrapper.append(pr)
    if pr is not None and _ppr_only_change(bp, rp):
        # The ONLY change is the paragraph mark (style/numbering). A
        # del+ins of identical text cannot express rejectable formatting; the
        # pPrChange above is the whole change, so emit no run wrapper at all.
        for child in list(rp):
            if child is not rp.find(_w("pPr")):
                wrapper.append(copy.deepcopy(child))
        return wrapper
    del_el = _track_change("del", counter, ts)
    for child in list(bp):
        if child is not bp.find(_w("pPr")):
            del_el.append(copy.deepcopy(child))
    for t in del_el.iter(_w("t")):
        t.tag = _w("delText")
    ins_el = _track_change("ins", counter, ts)
    for child in list(rp):
        if child is not rp.find(_w("pPr")):
            ins_el.append(copy.deepcopy(child))
    wrapper.append(del_el)
    wrapper.append(ins_el)
    return wrapper


# The built-in redline holds every part of BOTH packages in memory. Cap the
# decompressed bytes per part and in total (the same idea as
# MEDIA_PART_MAX_BYTES/MEDIA_TOTAL_MAX_BYTES for embedded media) so a crafted
# DOCX is a recorded backend failure instead of an out-of-memory kill.
REDLINE_PART_MAX_BYTES = 64 * 1024 * 1024
REDLINE_TOTAL_MAX_BYTES = 256 * 1024 * 1024

# The OOXML package / officeDocument relationship namespaces.
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_DOCUMENT_RELS_PART = "word/_rels/document.xml.rels"
_CONTENT_TYPES_PART = "[Content_Types].xml"


def _document_rels_raw(path: Path) -> bytes:
    with zipfile.ZipFile(path) as z:
        return _docx_xml_part(z, _DOCUMENT_RELS_PART) or b""


def _rel_entries(raw: bytes) -> list:
    if not raw:
        return []
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return []
    return [dict(el.attrib) for el in root
            if el.tag.rsplit("}", 1)[-1] == "Relationship"]


def _relationship_remap(base_ids, rev_ids, unchanged=()) -> dict:
    """Fresh ids for REVISED relationships that are not the base's own bytes.

    An unchanged hyperlink/image keeps its base id: remapping it made a
    byte-identical paragraph compare unequal and the writer emitted a whole
    paragraph delete+insert.
    """
    taken = set(base_ids) | set(rev_ids)
    out, n = {}, 1
    for old in rev_ids:
        if old in unchanged:
            continue
        while True:
            new = f"rIdP{n}"
            n += 1
            if new not in taken:
                break
        out[old] = new
        taken.add(new)
    return out


def _merged_document_rels(base_raw: bytes, rev_raw: bytes, remap: dict) -> bytes:
    """Union of the base and revised document relationships (F50).

    The redline body is built from the BASE document.xml with w:del copies of
    deleted paragraphs/runs, so every relationship id that base content can
    reference must still resolve. Using only the revised `.rels` left deleted
    drawings with dangling `r:embed` ids. Revised ids are remapped first, so a
    reused id can never point base content at revised bytes.
    """
    merged, seen = [], set()
    for e in _rel_entries(base_raw):
        if e.get("Id") and e["Id"] not in seen:
            merged.append(e)
            seen.add(e["Id"])
    for e in _rel_entries(rev_raw):
        e = dict(e)
        old = e.get("Id")
        if old in remap:
            e["Id"] = remap[old]
        if e.get("Id") and e["Id"] not in seen:
            merged.append(e)
            seen.add(e["Id"])
    ET.register_namespace("", _PKG_REL_NS)
    root = ET.Element("{" + _PKG_REL_NS + "}Relationships")
    for e in merged:
        ET.SubElement(root, "{" + _PKG_REL_NS + "}Relationship", e)
    return ET.tostring(root, encoding="UTF-8", xml_declaration=True)


_CONTENT_TYPE_ENTRY_RE = re.compile(
    r"<(?:[A-Za-z_][\w.-]*:)?(?:Default|Override)\b[^>]*/>"
    r"|<(?:[A-Za-z_][\w.-]*:)?(?:Default|Override)\b[^>]*>.*?"
    r"</(?:[A-Za-z_][\w.-]*:)?(?:Default|Override)\s*>", re.S)


def _decode_ooxml_xml(raw: bytes) -> tuple:
    """(text, codec, had_bom) for an OOXML XML part.

    OOXML parts may be UTF-16 with a BOM; decoding them as UTF-8 produced
    replacement characters and NUL bytes, so the merged part was unparseable
    (F068).
    """
    raw = raw or b""
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", "replace"), "utf-16-le", True
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace"), "utf-16-be", True
    return raw.decode("utf-8", "replace"), "utf-8", False


def _encode_ooxml_xml(text: str, codec: str, had_bom: bool) -> bytes:
    out = text.encode(codec, "replace")
    if had_bom:
        out = (b"\xff\xfe" if codec == "utf-16-le" else b"\xfe\xff") + out
    return out


def _content_type_entries(raw: bytes) -> list:
    """Every Default/Override element, in either XML spelling (F03).

    A content-types part is legal XML whether its entries are self-closing or
    carry an explicit closing tag, and attributes may use single quotes. The
    old self-closing/double-quote regex missed the other spellings, so a
    retained base-only part got no content type.
    """
    text = _decode_ooxml_xml(raw)[0]
    # A commented-out entry is not an entry; scanning raw XML let a comment in
    # the revised table suppress the base's real Default/Override (F025).
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return [m.group(0) for m in _CONTENT_TYPE_ENTRY_RE.finditer(text)]


def _content_type_key(entry: str) -> tuple:
    # Key by the LOCAL tag name: a namespace prefix (`<ct:Default`) is not part
    # of the entry's identity, and matching `\w+` here would key it as "ct".
    tag_m = re.match(r"<(?:[A-Za-z_][\w.-]*:)?(\w+)", entry)
    key_m = re.search(r"\b(?:Extension|PartName)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')",
                      entry)
    value = ""
    if key_m:
        value = key_m.group(1) if key_m.group(1) is not None else key_m.group(2)
    # A PartName is a URI: `/word/media/image%201.png` and
    # `/word/media/image 1.png` name the SAME part. Comparing the raw spelling
    # kept a dangling Override and emitted two content types for one part
    # (F024). `Extension` is not a URI but is harmless to decode.
    value = url_unquote(value)
    return ((tag_m.group(1) if tag_m else ""), value.lower())


def _content_type_entry_with_prefix(entry: str, pfx: str) -> str:
    """Serialize an entry under the output root's namespace prefix.

    The entry may come from a base part that spells the prefix differently (or
    not at all), so strip whatever prefix it carries before adding the output's.
    """
    return re.sub(r"<(/?)(?:[A-Za-z_][\w.-]*:)?(?=(?:Default|Override)\b)",
                  lambda m: "<" + m.group(1) + pfx, entry)


def _merge_content_types(base_raw: bytes, rev_raw: bytes) -> bytes:
    """The revised content-types table plus every base entry it dropped (F50).

    Keeping a base-only media/header part requires its Default/Override, or the
    package carries a part no content type declares.
    """
    if not rev_raw:
        return base_raw
    # Preserve the revised part's own encoding (UTF-16 is legal OOXML) or the
    # re-encoded UTF-8 output corrupts it (F068).
    text, _codec, _had_bom = _decode_ooxml_xml(rev_raw)
    have = {_content_type_key(e) for e in _content_type_entries(rev_raw)}
    extras = []
    for e in _content_type_entries(base_raw):
        k = _content_type_key(e)
        if k not in have:
            extras.append(e)
            have.add(k)
    # The root tag may be namespace-prefixed (`<ct:Types>`); every inserted
    # entry must be serialized under that SAME prefix (and a base entry that
    # carries its own, possibly different, prefix must not keep it).
    root_m = re.search(r"</(?P<pfx>[A-Za-z_][\w.-]*:)?Types\s*>", text)
    if extras and root_m:
        pfx = root_m.group("pfx") or ""
        payload = "".join(_content_type_entry_with_prefix(e, pfx) for e in extras)
        text = text[:root_m.start()] + payload + text[root_m.start():]
    elif extras:
        # A legal self-closing root (`<Types/>`) has no closing tag for the
        # insertion point, so every base entry used to be dropped (F026).
        empty_m = re.search(
            r"<(?P<pfx>[A-Za-z_][\w.-]*:)?Types(?P<attrs>[^>]*?)/>", text)
        if empty_m:
            pfx = empty_m.group("pfx") or ""
            payload = "".join(_content_type_entry_with_prefix(e, pfx) for e in extras)
            text = (text[:empty_m.start()]
                    + f"<{pfx}Types{empty_m.group('attrs')}>"
                    + payload
                    + f"</{pfx}Types>"
                    + text[empty_m.end():])
    return _encode_ooxml_xml(text, _codec, _had_bom)


def builtin_tracked_changes(base_docx: Path, revised_docx: Path, out_docx: Path) -> dict:
    """Write a tracked-changes .docx using the standard library only.

    Paragraph- and word-level w:ins/w:del built from the BASE package, so the
    surrounding document survives. Byte-identical paragraphs are copied
    verbatim; a paragraph whose text is equal but whose XML differs (a soft line
    break, tab, drawing, field or formatting-only run changed) is marked as a
    whole-paragraph change, so accepting it yields the revised paragraph and
    rejecting it yields the base; a changed paragraph is rebuilt from its own
    runs, and each run's `rPr` (character formatting) is carried into the
    w:del/w:ins copy, so only the changed paragraph's text is re-derived. This
    backend is still last in the chain and is named as such in the manifest: it
    cannot represent edits inside tables/content controls (see below).

    What it canNOT represent: edits INSIDE non-paragraph body content. Tables,
    content controls (w:sdt) and section properties are taken from the revised
    package at their revised positions, but no w:ins/w:del is written inside
    them, so an edit inside a table is not marked. That is detected and reported
    (``non_paragraph_changed``) rather than silently dropped; use a real
    tracked-changes backend when the diff touches tables.
    """
    base_raw, base_root = _docx_root(base_docx)
    # Merge the relationship tables before the revised body is parsed: every
    # revised r:id/r:embed is remapped to a fresh id, so the payload (base runs
    # + revised runs) can carry BOTH graphs without an id collision (F50).
    _base_rels_raw = _document_rels_raw(base_docx)
    _rev_rels_raw = _document_rels_raw(revised_docx)
    _base_rel_entries = _rel_entries(_base_rels_raw)
    _rev_rel_entries = _rel_entries(_rev_rels_raw)
    _base_rel_ids = [e.get("Id") for e in _base_rel_entries if e.get("Id")]
    _rev_rel_ids = [e.get("Id") for e in _rev_rel_entries if e.get("Id")]
    _base_rel_by_id = {e.get("Id"): e for e in _base_rel_entries if e.get("Id")}

    def _rel_same(a, b) -> bool:
        return all(str(a.get(k) or "") == str(b.get(k) or "")
                   for k in ("Type", "Target", "TargetMode"))

    _unchanged_rel_ids = {e.get("Id") for e in _rev_rel_entries
                          if e.get("Id") in _base_rel_by_id
                          and _rel_same(_base_rel_by_id[e["Id"]], e)}
    _rev_rel_remap = _relationship_remap(_base_rel_ids, _rev_rel_ids,
                                         unchanged=_unchanged_rel_ids)
    _, rev_root = _docx_root(revised_docx)
    if _rev_rel_remap:
        for _el in rev_root.iter():
            for _attr, _val in list(_el.attrib.items()):
                if _attr.startswith("{" + _OFFICE_REL_NS + "}") and _val in _rev_rel_remap:
                    _el.attrib[_attr] = _rev_rel_remap[_val]
    base_body, rev_body = base_root.find(_w("body")), rev_root.find(_w("body"))
    if base_body is None or rev_body is None:
        raise RuntimeError("docx without a w:body element")
    base_paras, rev_paras = list(base_body.findall(_w("p"))), list(rev_body.findall(_w("p")))
    base_texts = [_para_text(p) for p in base_paras]
    rev_texts = [_para_text(p) for p in rev_paras]
    base_extra = [ET.tostring(c) for c in base_body if c.tag != _w("p")]
    rev_extra = [ET.tostring(c) for c in rev_body if c.tag != _w("p")]
    non_paragraph_changed = base_extra != rev_extra
    # A paired non-paragraph child whose bytes differ also changes INSIDE the
    # child; the relocation warning must keep reporting that the writer cannot
    # mark such edits (R02).
    non_paragraph_internal_changed = False
    counter, ts = [0], datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_body = ET.Element(_w("body"))
    n_ins = n_del = 0
    # Non-paragraph body children (w:tbl, w:sdt, w:sectPr, ...) must keep their
    # position RELATIVE to the paragraphs around them. Appending them all after
    # the paragraph diff relocated every inline table to the end of the redline
    # -- silent layout corruption, and non_paragraph_changed stays False when the
    # table bytes are identical in base and revised.
    # Anchor the non-paragraph body children on BOTH sequences. The revised
    # count keeps a table after an INSERTED paragraph (D-052); the base count
    # keeps a table after a DELETED paragraph from jumping ahead of the w:del,
    # so rejecting all changes reproduces the base order. A child is emitted
    # only once the paragraphs before it in EACH body have been emitted.
    base_extra_anchor, base_seen = [], 0
    for child in list(base_body):
        if child.tag == _w("p"):
            base_seen += 1
        else:
            base_extra_anchor.append(base_seen)
    rev_anchored, rev_seen = [], 0
    for child in list(rev_body):
        if child.tag == _w("p"):
            rev_seen += 1
        else:
            # (revised paras before, base paras before, child, paired)
            rev_anchored.append([rev_seen, 0, child, False])
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, base_extra, rev_extra, autojunk=False).get_opcodes():
        if tag in ("equal", "replace"):
            # Pair each revised child with its base counterpart (a changed table
            # is a replace: same slot, different bytes).
            for off in range(min(i2 - i1, j2 - j1)):
                rev_anchored[j1 + off][1] = base_extra_anchor[i1 + off]
                rev_anchored[j1 + off][3] = True
                if base_extra[i1 + off] != rev_extra[j1 + off]:
                    non_paragraph_internal_changed = True
    # The paragraph correspondence, from the SAME diff the emit loop uses.
    # A non-paragraph child that sits at a consistent place in both bodies can
    # wait for BOTH anchors. When the bodies disagree about its order (a table
    # moved from after a paragraph to before it), no single unmarked position
    # satisfies both; the REVISED position must win (accepting all changes has
    # to reproduce the revised package) and the relocation is reported instead
    # of emitted silently at the base position (F44). A child inserted only in
    # the revised body has no base-order constraint at all.
    para_ops = difflib.SequenceMatcher(
        None, base_texts, rev_texts, autojunk=False).get_opcodes()
    rev_of_base = [None] * len(base_paras)
    base_of_rev = [None] * len(rev_paras)
    for tag, i1, i2, j1, j2 in para_ops:
        if tag == "equal":
            common = i2 - i1
        elif tag == "replace":
            common = min(i2 - i1, j2 - j1)
        else:
            common = 0
        for off in range(common):
            rev_of_base[i1 + off] = j1 + off
            base_of_rev[j1 + off] = i1 + off
    max_rev_before_base = [-1] * (len(base_paras) + 1)
    for i in range(len(base_paras)):
        max_rev_before_base[i + 1] = max(
            max_rev_before_base[i],
            rev_of_base[i] if rev_of_base[i] is not None else -1)
    max_base_before_rev = [-1] * (len(rev_paras) + 1)
    for j in range(len(rev_paras)):
        max_base_before_rev[j + 1] = max(
            max_base_before_rev[j],
            base_of_rev[j] if base_of_rev[j] is not None else -1)
    emitted_base = emitted_rev = flushed = 0
    non_paragraph_relocated = False

    def _relocated(entry) -> bool:
        """Does this paired child's base position contradict its revised one?"""
        rev_before, base_before, _child, paired = entry
        if not paired:
            return False
        return (max_rev_before_base[base_before] >= rev_before
                or max_base_before_rev[rev_before] >= base_before)

    def flush_anchored() -> None:
        nonlocal flushed, non_paragraph_changed, non_paragraph_relocated
        while flushed < len(rev_anchored):
            entry = rev_anchored[flushed]
            if _relocated(entry):
                # The revised position is the contract here; waiting for the
                # base anchor would place the child after paragraphs the
                # revised body puts it before.
                if entry[0] > emitted_rev:
                    break
                non_paragraph_changed = True
                non_paragraph_relocated = True
            elif not (entry[0] <= emitted_rev and entry[1] <= emitted_base):
                break
            new_body.append(copy.deepcopy(entry[2]))
            flushed += 1

    def emit(element, base_after=None, rev_after=None) -> None:
        """Append one element, then flush every anchored child whose base AND
        revised paragraph prefixes have now been emitted."""
        nonlocal emitted_base, emitted_rev
        new_body.append(element)
        if base_after is not None:
            emitted_base = max(emitted_base, base_after)
        if rev_after is not None:
            emitted_rev = max(emitted_rev, rev_after)
        flush_anchored()

    def same_para_xml(a, b) -> bool:
        """Paragraph CONTENT equality: the tail (inter-paragraph whitespace)
        is not part of the paragraph, and a different pretty-print must not
        turn every equal paragraph into a whole-paragraph change.

        Word stamps a new w:rsidR/w:rsidRPr/w:rsidP (and may renumber
        paraId/textId) on every save, even when no character changed. Comparing
        the raw serialisation made a resaved, unchanged manuscript one giant
        delete+insert, which the fidelity check then reported as over-marking.
        Those ids are per-save bookkeeping, not content: strip them (and the
        proofing marks) before the comparison.
        """
        _volatile = re.compile(
            rb"\s(?:[A-Za-z0-9_]+:)?(?:rsid[A-Za-z]*|paraId|textId|durableId)=\"[^\"]*\"")

        def body(el):
            cp = copy.deepcopy(el)
            cp.tail = None
            raw = ET.tostring(cp)
            raw = _volatile.sub(b"", raw)
            raw = re.sub(rb"<w:proofErr\b[^>]*/>", b"", raw)
            return raw
        return body(a) == body(b)

    flush_anchored()                                    # before the first revised para
    for tag, i1, i2, j1, j2 in para_ops:
        if tag == "equal":
            for k in range(i1, i2):
                rp_index = j1 + (k - i1)
                bp, rp = base_paras[k], rev_paras[rp_index]
                if same_para_xml(bp, rp):
                    emit(copy.deepcopy(bp), base_after=k + 1, rev_after=rp_index + 1)
                else:
                    # The text is equal, but the paragraph XML is not: a run was
                    # merely re-split (Word/LibreOffice re-save, python-docx), or
                    # a soft line break, tab, drawing, field char or a
                    # formatting-only run changed. `_replace_para` emits no
                    # ins/del for a pure re-split and still falls back to the
                    # lossless whole-paragraph markup for any real mark change.
                    new_p = _replace_para(bp, rp, counter, ts)
                    emit(new_p, base_after=k + 1, rev_after=rp_index + 1)
                    # A paragraph-carried section break is layout, which this
                    # writer cannot mark with w:ins/w:del; report it instead of
                    # silently keeping the revised section on reject-all.
                    if (_para_child_ppr_bytes(bp, "sectPr")
                            != _para_child_ppr_bytes(rp, "sectPr")):
                        non_paragraph_changed = True
                    if any(e.tag in (_w("ins"), _w("del")) for e in new_p.iter()):
                        n_del += 1
                        n_ins += 1
        elif tag == "delete":
            for k in range(i1, i2):
                emit(_wrap_para(base_paras[k], "del", True, counter, ts), base_after=k + 1)
                n_del += 1
        elif tag == "insert":
            for off, p in enumerate(rev_paras[j1:j2]):
                emit(_wrap_para(p, "ins", False, counter, ts),
                     base_after=i1, rev_after=j1 + off + 1)
                n_ins += 1
        else:
            common = min(i2 - i1, j2 - j1)
            for k in range(common):
                _bp, _rp = base_paras[i1 + k], rev_paras[j1 + k]
                if (_para_child_ppr_bytes(_bp, "sectPr")
                        != _para_child_ppr_bytes(_rp, "sectPr")):
                    # A text edit in a paragraph that also carries the section
                    # break: the sectPrChange records the layout, and the
                    # unmarked interior change is reported.
                    non_paragraph_changed = True
                emit(_replace_para(_bp, _rp, counter, ts),
                     base_after=i1 + k + 1, rev_after=j1 + k + 1)
                n_del += 1
                n_ins += 1
            for k in range(i1 + common, i2):
                emit(_wrap_para(base_paras[k], "del", True, counter, ts), base_after=k + 1)
                n_del += 1
            for off, p in enumerate(rev_paras[j1 + common:j2]):
                emit(_wrap_para(p, "ins", False, counter, ts),
                     base_after=i2, rev_after=j1 + common + off + 1)
                n_ins += 1
    emitted_base = max(emitted_base, len(base_paras))
    emitted_rev = max(emitted_rev, len(rev_paras))
    flush_anchored()                                    # remainder, incl. a trailing sectPr
    base_body.clear()
    for child in list(new_body):
        base_body.append(child)
    payload = _serialize_document(base_root, base_raw)
    out_docx.parent.mkdir(parents=True, exist_ok=True)

    # Every OTHER package part (headers, footers, footnotes/endnotes, comments,
    # media) used to be copied from the BASE while only word/document.xml was
    # substituted, so a revised header/media change was silently dropped with no
    # warning. Carry the revised bytes and report that their internal changes are
    # not marked (F167).
    def _parts(path) -> dict:
        """Every ZIP part's bytes, under a decompressed-size budget.

        A DOCX is a ZIP: a few-megabyte file can inflate to gigabytes of
        highly-compressible parts, and this last-resort backend read BOTH
        packages whole and kept the two dicts alive while serialising the output
        (a DOCX bomb). The embedded-media reader already caps per-part and total
        bytes; do the same here and REFUSE an over-budget package, which the
        caller records as a failed backend attempt instead of an OOM kill.
        """
        out, total = {}, 0
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                size = int(info.file_size)
                if size > REDLINE_PART_MAX_BYTES \
                        or total + size > REDLINE_TOTAL_MAX_BYTES:
                    raise OSError(
                        f"refusing {Path(path).name}: its decompressed parts exceed the "
                        f"redline byte budget ({info.filename} claims {size} bytes; "
                        f"{total} already read)")
                # The declared size is attacker-controlled: read through a
                # bounded stream and count the REAL bytes (F04).
                with z.open(info) as fh:
                    payload = fh.read(REDLINE_PART_MAX_BYTES + 1)
                if len(payload) > REDLINE_PART_MAX_BYTES \
                        or total + len(payload) > REDLINE_TOTAL_MAX_BYTES:
                    raise OSError(
                        f"refusing {Path(path).name}: its decompressed parts exceed the "
                        f"redline byte budget ({info.filename} expanded to "
                        f"{len(payload)} bytes; {total} already read)")
                out[info.filename] = payload
                total += len(payload)
        return out

    base_parts, rev_parts = _parts(base_docx), _parts(revised_docx)
    changed_parts = []
    for name in sorted(set(base_parts) | set(rev_parts)):
        if name == "word/document.xml" or name.startswith("docProps/"):
            continue                    # docProps are volatile save bookkeeping
        if base_parts.get(name) != rev_parts.get(name):
            changed_parts.append(name)
    # Keep the BASE-ONLY parts too (a deleted paragraph's drawing/hyperlink may
    # still reference them inside w:del), and give them a relationship and a
    # content-type entry. The union makes every r:id/r:embed in the retained
    # base body resolvable (F50); keeping the revised-only behavior left
    # dangling ids and Word reported unreadable content.
    _rev_names_lower = {n.lower() for n in rev_parts}
    _dropped_here = {n.lower() for n in base_parts
                     if n.lower().startswith("docprops/thumbnail.")
                     and n.lower() not in _rev_names_lower}

    def _rel_target_part(source_part: str, target: str) -> str:
        """The package part a relationship Target names, or ""."""
        target = str(target or "").strip()
        if (not target or target.startswith("#")
                or re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", target)):
            return ""
        # An OPC relationship Target is a URI reference: a part named
        # `word/media/image 1.png` is stored as `media/image%201.png`. Comparing
        # the raw percent-encoded spelling against the archive name dropped the
        # retained base-only part and left its `r:embed` dangling (F02).
        target = url_unquote(target)
        if target.startswith("/"):
            return posixpath.normpath(target.lstrip("/"))
        return posixpath.normpath(
            posixpath.join(posixpath.dirname(source_part), target))

    def _rels_part_for(part: str) -> str:
        directory, _, leaf = part.rpartition("/")
        return f"{directory}/_rels/{leaf}.rels" if directory else f"_rels/{leaf}.rels"

    def _base_only_referenced(entries: list, source_part: str) -> set:
        """Base-only parts the merged relationships (transitively) reference.

        F50 needs a base-only media/header part kept when the retained w:del
        body or the merged `.rels` still points at it. Keeping EVERY base-only
        part, however, carried a part the revised package dropped and nothing
        referenced any more, so accepting all changes no longer reproduced the
        revised package (F251).
        """
        keep, stack = set(), []
        # OPC part names are case-insensitive (ISO/IEC 29500-2), and the
        # pruner below already lowercases both sides. Comparing the target
        # exactly kept a base-only media part out of the retained set for a
        # legal case-variant Target, then pruned its relationship while the
        # retained body still carried the r:embed (F122).
        base_lower = {n.lower(): n for n in base_parts}
        rev_lower = {n.lower() for n in rev_parts}
        keep_lower = set()

        def _add(source: str, rels: list) -> None:
            for rel in rels:
                if str(rel.get("TargetMode") or "").lower() == "external":
                    continue
                name = _rel_target_part(source, rel.get("Target"))
                lname = name.lower()
                if (lname and lname in base_lower and lname not in rev_lower
                        and lname not in keep_lower):
                    keep_lower.add(lname)
                    keep.add(base_lower[lname])
                    stack.append(base_lower[lname])

        _add(source_part, entries)
        seen = set()
        while stack:
            part = stack.pop()
            if part.lower() in seen:
                continue
            seen.add(part.lower())
            rels_name = _rels_part_for(part)
            real_rels = base_lower.get(rels_name.lower())
            if real_rels is not None:
                keep.add(real_rels)
                _add(part, _rel_entries(base_parts[real_rels]))
        return keep

    _merged_rels = None
    if _DOCUMENT_RELS_PART in base_parts or _DOCUMENT_RELS_PART in rev_parts:
        _merged_rels = _merged_document_rels(
            base_parts.get(_DOCUMENT_RELS_PART, b""),
            rev_parts.get(_DOCUMENT_RELS_PART, b""), _rev_rel_remap)
    _keep_base_only = set()
    if _merged_rels is not None:
        _keep_base_only = _base_only_referenced(_rel_entries(_merged_rels),
                                                "word/document.xml")
    # The package-level relationship part is the OPC entry point; it is not a
    # target of document.xml.rels, but a package without it is unreadable.
    if "_rels/.rels" in base_parts and "_rels/.rels" not in rev_parts:
        _keep_base_only.add("_rels/.rels")
    # A part that is neither in the revised package nor referenced by the
    # merged relationships is DROPPED: remove its pointers too, because a
    # relationship/Override naming a missing part is an OPC integrity
    # violation (Word answers "unreadable content").
    # OPC part names are CASE-INSENSITIVE: a base `Image1.PNG` and a revised
    # `image1.png` are the same part, and the exact-case test here put the
    # revised part's lowercased name in `dropped`, pruning its relationships
    # while the body kept the r:embed (F011).
    _rev_part_names_lower = {n.lower() for n in rev_parts}
    _dropped_parts = _dropped_here | {
        n.lower() for n in base_parts
        if n.lower() not in _rev_part_names_lower and n not in _keep_base_only}
    if _merged_rels is not None:
        _merged_rels = _prune_dropped_part_references(
            _merged_rels, _DOCUMENT_RELS_PART, _dropped_parts, [])
    _merged_ct = None
    if _CONTENT_TYPES_PART in base_parts or _CONTENT_TYPES_PART in rev_parts:
        _merged_ct = _merge_content_types(
            base_parts.get(_CONTENT_TYPES_PART, b""),
            rev_parts.get(_CONTENT_TYPES_PART, b""))
        _merged_ct = _prune_dropped_part_references(
            _merged_ct, _CONTENT_TYPES_PART, _dropped_parts, [])

    def _write_zip(f) -> None:
        with zipfile.ZipFile(base_docx) as zin, \
                zipfile.ZipFile(f, "w", zipfile.ZIP_DEFLATED) as zout:
            written = set()
            for item in zin.infolist():
                if item.is_dir():
                    continue
                if item.filename == "word/document.xml":
                    data = payload
                elif item.filename == _DOCUMENT_RELS_PART and _merged_rels is not None:
                    data = _merged_rels
                elif item.filename == _CONTENT_TYPES_PART and _merged_ct is not None:
                    data = _merged_ct
                elif item.filename not in rev_parts:
                    # A base-only part survives only when the retained base body
                    # / merged relationships still reference it (F50/F251).
                    if item.filename not in _keep_base_only:
                        continue
                    data = base_parts[item.filename]
                else:
                    data = rev_parts[item.filename]
                zout.writestr(item, data)
                written.add(item.filename)
            for name in sorted(rev_parts):
                if name in written or name == "word/document.xml":
                    continue
                data = rev_parts[name]
                if name == _DOCUMENT_RELS_PART and _merged_rels is not None:
                    data = _merged_rels
                elif name == _CONTENT_TYPES_PART and _merged_ct is not None:
                    data = _merged_ct
                zout.writestr(name, data)

    _atomic_write_bytes(tmp_path_for(out_docx), out_docx, _write_zip, binary=True)
    info = {"paragraphs_inserted": n_ins, "paragraphs_deleted": n_del,
            "revision_ids": counter[0],
            "non_paragraph_changed": non_paragraph_changed,
            "non_document_parts_changed": changed_parts}
    warnings = []
    if non_paragraph_relocated:
        warning = ("tables/content-controls/section properties MOVED relative to the "
                   "paragraphs; the built-in writer places them at their revised "
                   "positions (accepting all changes reproduces the revised body), but "
                   "rejecting all changes does not reproduce the base order")
        if non_paragraph_internal_changed:
            warning += ("; the revised non-paragraph content also differs, and the "
                        "built-in writer does NOT mark changes inside it")
        warnings.append(warning + " -- inspect the diff with a real tracked-changes backend")
    elif non_paragraph_changed:
        warnings.append("tables/content-controls/section properties differ between base and "
                        "revised; the built-in writer keeps the revised ones in place but "
                        "does NOT mark changes inside them -- inspect the diff with a real "
                        "tracked-changes backend")
    if changed_parts:
        shown = ", ".join(changed_parts[:8]) + (" ..." if len(changed_parts) > 8 else "")
        warnings.append(f"package part(s) outside word/document.xml differ between base and "
                        f"revised ({shown}); the built-in writer carries the revised parts but "
                        f"does NOT mark changes inside them -- inspect the diff with a real "
                        f"tracked-changes backend")
    if warnings:
        info["warning"] = "; ".join(warnings)
    return info


def redline_markup_weight(docx: Path) -> dict:
    """Words the tracked-changes document marks: {"ins": n, "del": n}."""
    try:
        _, base_root = _docx_root(docx)
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError, ValueError,
            zlib.error, EOFError):
        # `ET.fromstring` raises ValueError (not ParseError) for a document
        # declaring a multi-byte encoding; `docx_is_readable` already catches
        # it and this helper promises the same non-throwing contract (F12).
        # A corrupt DEFLATE stream raises zlib.error/EOFError from zipfile.
        return {"ins": 0, "del": 0}

    def marked_words(root, wrapper: str, text_tag: str) -> int:
        """Words under the OUTERMOST `wrapper` elements only.

        Word writes NESTED `w:ins`/`w:del` (the judge-view sanitizer documents
        and unwraps them). Counting every element's descendants counted an inner
        run's text once for the inner element and again for the outer one,
        inflating the over-marking check on a faithful redline (F79).
        """
        total = 0

        def walk(node, inside: bool) -> None:
            nonlocal total
            for child in node:
                if child.tag == _w(wrapper):
                    if not inside:
                        # Adjacent runs can spell ONE word (`corre` + `spondence`):
                        # joining their text with a space counted two words and
                        # inflated the over-marking gate (F158).
                        total += len("".join(
                            t.text or "" for t in child.iter(_w(text_tag))).split())
                    walk(child, True)
                else:
                    walk(child, inside)

        walk(root, False)
        return total

    ins = marked_words(base_root, "ins", "t") + marked_words(base_root, "moveTo", "t")
    dele = (marked_words(base_root, "del", "delText")
            + marked_words(base_root, "moveFrom", "delText"))

    def words_in(el) -> int:
        return len("".join(t.text or "" for t in el.iter()
                           if t.tag in (_w("t"), _w("delText"))).split())

    # Row- and cell-level tracked changes carry their mark on the PROPERTIES
    # element (`w:trPr/w:ins`, `w:tcPr/w:cellIns|cellDel`), not on a run, so the
    # run-only counter weighed a valid row insertion/deletion/move as 0 and the
    # fidelity gate rejected the Word redline.
    for tr in base_root.iter(_w("tr")):
        trpr = tr.find(_w("trPr"))
        if trpr is None:
            continue
        if trpr.find(_w("ins")) is not None:
            ins += words_in(tr)
        if trpr.find(_w("del")) is not None:
            dele += words_in(tr)
    for tc in base_root.iter(_w("tc")):
        tcpr = tc.find(_w("tcPr"))
        if tcpr is None:
            continue
        if tcpr.find(_w("cellIns")) is not None:
            ins += words_in(tc)
        if tcpr.find(_w("cellDel")) is not None:
            dele += words_in(tc)
    return {"ins": ins, "del": dele}


def redline_minimal_weight(base: Path, revised: Path) -> dict:
    """The least markup a FAITHFUL redline needs for this pair.

    Paragraph-aligned, then word-level inside the paired paragraphs (the
    built-in writer's own alignment). A redline may legitimately exceed it (a
    moved paragraph is delete+insert to every engine that does not track
    moves), so the check this feeds only fires on the order-of-magnitude
    over-marking a whole-paragraph fallback produces -- the 2026-10-14 CNB
    main-text redline marked 624 words for 84 words of real change.
    """
    words = lambda s: len(re.findall(r"\S+\s*", s or ""))          # noqa: E731
    try:
        _, base_root = _docx_root(base)
        _, rev_root = _docx_root(revised)
        base_body, rev_body = base_root.find(_w("body")), rev_root.find(_w("body"))
        # The MARKED weight counts every w:ins/w:del word anywhere under
        # word/document.xml (table cells included), so the minimal estimate must
        # count the same regions or a faithful table-heavy redline looks
        # order-of-magnitude over-marked and is rejected (F250).
        base_texts = [_para_text(p) for p in base_body.iter(_w("p"))]
        rev_texts = [_para_text(p) for p in rev_body.iter(_w("p"))]
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError, AttributeError,
            ValueError, LookupError, zlib.error, EOFError):
        # `ET.fromstring` raises ValueError/LookupError for a document declaring
        # a multi-byte/unknown encoding; this helper documents that it never
        # raises, and `redline_fidelity` calls it unguarded (F013).
        return {"ins": 0, "del": 0}
    ins = dele = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(
            None, base_texts, rev_texts, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            ins += sum(words(t) for t in rev_texts[j1:j2])
            continue
        if tag == "delete":
            dele += sum(words(t) for t in base_texts[i1:i2])
            continue
        common = min(i2 - i1, j2 - j1)
        for k in range(common):
            a = re.findall(r"\S+\s*", base_texts[i1 + k])
            b = re.findall(r"\S+\s*", rev_texts[j1 + k])
            for op, a1, a2, b1, b2 in difflib.SequenceMatcher(
                    None, a, b, autojunk=False).get_opcodes():
                if op in ("insert", "replace"):
                    ins += b2 - b1
                if op in ("delete", "replace"):
                    dele += a2 - a1
        ins += sum(words(t) for t in rev_texts[j1 + common:j2])
        dele += sum(words(t) for t in base_texts[i1 + common:i2])
    return {"ins": ins, "del": dele}


def _docx_body_paragraph_texts(path: Path):
    """Every body paragraph's text (table cells included), or None if unreadable.

    Used only to recognise an UNMARKED COPY of one of the two inputs: a
    zero-markup file whose text inventory is exactly one input's proves the
    backend never compared the pair (F016).
    """
    try:
        _, root = _docx_root(path)
        body = root.find(_w("body"))
        return ([_para_text(p) for p in body.iter(_w("p"))]
                if body is not None else [])
    except (OSError, zipfile.BadZipFile, KeyError, ET.ParseError,
            AttributeError, RuntimeError, ValueError, zlib.error, EOFError):
        return None


def redline_fidelity(base: Path, revised: Path, out: Path) -> dict:
    """How faithful `out` is, as far as a code-side check can tell.

    `over_marked` is the red-flag the 2026-10-14 run needed: a backend that
    rewrites whole paragraphs when it cannot diff their runs (docx-trackdiff's
    granular fallback) marks an order of magnitude more words than the pair
    really changes, which a reader takes for "a huge edit". The tracking stage
    records these numbers per attempt and prefers the least-marked backend.
    """
    marked = redline_markup_weight(out)
    minimal = redline_minimal_weight(base, revised)
    marked_w = marked["ins"] + marked["del"]
    # A BASE document may already carry LIVE tracked changes (an earlier
    # revision round). The built-in writer copies an unchanged paragraph
    # verbatim -- with its `w:ins`/`w:del` -- so counting every word of the
    # OUTPUT charged the backend for markup it never wrote: a 300-word inherited
    # insertion beside a two-word edit scored 302 marked against 2 minimal and
    # rejected the backend as over-marking (F167). Only the markup BEYOND what
    # the inputs already carried is the backend's own.
    base_marked = redline_markup_weight(base)
    base_w = base_marked["ins"] + base_marked["del"]
    own_w = max(0, marked_w - base_w)
    minimal_w = minimal["ins"] + minimal["del"]
    over = bool(minimal_w) and own_w > max(3 * minimal_w, minimal_w + 200)
    # The opposite failure of over-marking is marking NOTHING: the pair's own
    # minimal weight proves the two documents differ, so a readable output with
    # zero own w:ins/w:del is suspicious. The decisive case is an output whose
    # text inventory is one of the INPUTS unchanged: the backend copied an input
    # instead of comparing the pair (a no-op compare, or the arguments in the
    # wrong order). The old result carried only `over_marked`, so such a copy
    # passed the only gate and was announced as the tracked copy (F016). The
    # copy is named, not just the count, so the caller cannot reject a writer
    # that legitimately reports an un-representable difference.
    under = bool(minimal_w) and own_w == 0
    copied_input = None
    if under:
        out_texts = _docx_body_paragraph_texts(out)
        if out_texts is not None:
            for _label, _src in (("base", base), ("revised", revised)):
                if out_texts == _docx_body_paragraph_texts(_src):
                    copied_input = _label
                    break
    return {"marked_words": marked_w, "minimal_words": minimal_w,
            "marked_ins": marked["ins"], "marked_del": marked["del"],
            "minimal_ins": minimal["ins"], "minimal_del": minimal["del"],
            "base_marked_words": base_w, "own_marked_words": own_w,
            "over_marked": over, "under_marked": under,
            "unmarked_input_copy": copied_input}


def redline_one_pair(tool: str, cmd_template: list, base: Path, revised: Path,
                     out: Path) -> dict:
    """Create one tracked-changes docx; returns the attempt log (never raises)."""
    # The Word-native compare engine (Word's own CompareDocuments through the
    # operator's `docx-compare` MCP server) is the FIRST choice for tracking the
    # differences between two .docx files. It is probed once per pair: an
    # unconfigured server is simply not in the chain, while a configured server
    # whose call fails is recorded and the next backend takes over.
    compare_spec = docx_compare_mcp_spec()
    if tool == "none":
        order = ()
    elif tool == "auto":
        order = ["docx-compare"] + ["redlines", "docx-trackdiff"] \
            + (["redline-cmd"] if cmd_template else []) + ["builtin"]
    elif tool == "builtin":
        # a user-supplied command is a request, not a last-resort fallback
        order = (["redline-cmd"] if cmd_template else []) + ["builtin"]
    else:
        order = [tool] + (["redline-cmd"] if cmd_template else [])
    # F165: an external backend writes `out` itself, so a planted symlink at a
    # `redlines/r<N>_<vid>/` directory would redirect that write outside --root.
    # Validate the whole parent chain before the first backend.
    try:
        _refuse_symlinked_parent(out)
    except NameError:                                        # pragma: no cover
        pass
    except OSError as e:
        # This function's contract is "returns the attempt log (never raises)".
        # The guard raises OSError for a symlinked ancestor (or a path blocked by
        # a file); the old `except NameError` let it escape, and `track_one_pair`
        # calls this with no try -- one symlinked `tracking/` directory aborted
        # the whole tracking pass (F168). Report it as a failed backend attempt.
        # The documented return is the attempt LOG OBJECT (the same shape the
        # normal path returns), not a bare list: every caller reads `res["ok"]`.
        return {"ok": False, "tool": None,
                "attempts": [{"backend": "output-guard", "cmd": [], "rc": None,
                              "ok": False, "detail": str(e)[:300]}],
                "validated_ooxml": False, "validation_detail": "no output",
                "warning": None}
    try:
        out.parent.mkdir(parents=True, exist_ok=True)  # external tools need the directory
    except OSError as e:
        # A regular FILE in the parent chain is not a symlink, so the guard
        # above passes and `mkdir` raised NotADirectoryError out of a function
        # documented never to raise (F35). Report it as a failed attempt.
        return {"ok": False, "tool": None,
                "attempts": [{"backend": "output-guard", "cmd": [], "rc": None,
                              "ok": False,
                              "detail": f"the output directory is blocked: {e}"[:300]}],
                "validated_ooxml": False, "validation_detail": "no output",
                "warning": None}

    # OUT must never be one of the INPUTS: drop_stale_out() unlinks it before
    # the first backend, so an operator typo or a caller deriving OUT from an
    # input destroyed the manuscript the diff was about. paper_redlines_adapter
    # already refuses this; the in-tree backend chain did not.
    for label, src in (("base", base), ("revised", revised)):
        try:
            same = out.resolve() == src.resolve()
            if not same and out.exists() and src.exists():
                same = os.path.samefile(out, src)
        except OSError:
            same = False
        if same:
            # Every caller reads result["ok"]; returning a bare LIST here raised
            # `TypeError: list indices must be integers` and aborted the
            # tracking pass instead of reporting the refused pair (F61).
            return {"ok": False, "tool": None,
                    "attempts": [{"backend": "input-guard", "cmd": [], "rc": None,
                                  "ok": False,
                                  "detail": f"refusing to use the {label} file as OUT: "
                                            f"it would be deleted before the diff"}],
                    "validated_ooxml": False, "validation_detail": "no output",
                    "warning": None}

    def drop_stale_out(backend_name: str):
        """Claim OUT for the next attempt; returns an attempt record on failure.

        `_run_redline_cmd` scores a backend by "rc == 0 and OUT is a readable
        OOXML package", so a file left at OUT by an earlier backend (or by a
        previous run) would be credited to a backend that wrote nothing at all.
        """
        try:
            out.unlink()
            return None
        except FileNotFoundError:
            return None
        except OSError as e:                                    # noqa: BLE001
            return {"backend": backend_name, "cmd": [], "rc": None, "ok": False,
                    "detail": f"cannot clear a stale output file: {e}"}

    attempts = []
    winner = None
    best = None                     # (marked words, temp copy, attempt record)
    for backend in order:
        stale = drop_stale_out(backend)
        if stale:
            attempts.append(stale)
            continue
        if backend == "redline-cmd":
            res = _run_redline_cmd(_argv_from_template(cmd_template, base, revised, out), out)
            res["backend"] = "redline-cmd"
            attempts.append(res)
        elif backend == "docx-compare":
            if not compare_spec:
                # Not an attempt: the machine has no usable compare server, so
                # the chain moves on. Recorded, so the manifest says why the
                # first-choice engine was not the one that produced the file --
                # WITH the probe's own reason (a missing command, a deleted
                # script, an uninstalled Node dependency), which is what tells
                # the operator what to fix.
                reason = mcp_server_unusable_reason(DOCX_COMPARE_MCP_SERVER)
                attempts.append({
                    "backend": REDLINE_COMPARE_BACKEND,
                    "cmd": ["mcp", DOCX_COMPARE_MCP_SERVER, DOCX_COMPARE_MCP_TOOL],
                    "rc": None, "ok": False, "skipped": True,
                    "detail": f"the {DOCX_COMPARE_MCP_SERVER!r} MCP server is not configured/"
                              f"startable on this machine"
                              + (f" ({reason})" if reason else "")
                              + "; the next redline backend was used"})
                continue
            res = mcp_compare_docx(compare_spec, base, revised, out)
            ooxml_ok, ooxml_detail = (docx_is_readable(out) if res.get("ok")
                                      else (False, "no output file"))
            detail = ooxml_detail if res.get("ok") else str(res.get("error") or "")[:300]
            attempts.append({
                "backend": REDLINE_COMPARE_BACKEND,
                "cmd": ["mcp", DOCX_COMPARE_MCP_SERVER, DOCX_COMPARE_MCP_TOOL,
                        str(base), str(revised), str(out)],
                "rc": 0 if (res.get("ok") and ooxml_ok) else None,
                "ok": bool(res.get("ok") and ooxml_ok), "detail": detail,
                "validated_ooxml": bool(ooxml_ok)})
        elif backend == "redlines":
            stale = drop_stale_out(backend)
            if stale:
                attempts.append(stale)
                continue
            res = _redlines_inproc(base, revised, out)
            ooxml_ok, ooxml_detail = (docx_is_readable(out) if res.get("ok")
                                      else (False, "no output file"))
            res["validated_ooxml"] = bool(ooxml_ok)
            if res.get("ok") and not ooxml_ok:
                res["ok"] = False
                res["detail"] = f"the engine wrote an unreadable package: {ooxml_detail}"
                attempts.append(res)
                continue
            attempts.append(res)
            if not res.get("ok"):
                # The engine was not importable (or failed): fall back to the
                # adapter CLI, which probes further interface shapes.
                adapter = redline_adapter_path()
                if not adapter.is_file():
                    attempts.append({"backend": "python-redlines[docxodus]", "ok": False,
                                     "rc": None, "detail": f"adapter missing: {adapter}"})
                else:
                    res2 = _run_redline_cmd([sys.executable, str(adapter), str(base),
                                             str(revised), str(out)], out)
                    res2["backend"] = "python-redlines[docxodus]"
                    attempts.append(res2)
        elif backend == "docx-trackdiff":
            # The shipped docx-trackdiff CLI accepts exactly `old new out`
            # (argparse); its `--base/--revised/--out` form exits 2 and the
            # package has no `__main__`, so the old chain logged two guaranteed
            # failures per pair before giving up (F195).
            for argv in (["docx-trackdiff", str(base), str(revised), str(out)],):
                stale = drop_stale_out(backend)
                if stale:
                    attempts.append(stale)
                    break
                res = _run_redline_cmd(argv, out)
                res["backend"] = "docx-trackdiff"
                attempts.append(res)
                if res["ok"]:
                    break
        else:
            try:
                info = builtin_tracked_changes(base, revised, out)
                # The README's contract for `ok` is "the backend exited 0 AND
                # the file it wrote is a readable OOXML package"; the builtin
                # branch alone recorded ok=True without that check.
                _readable, _why = docx_is_readable(out)
                attempts.append({"backend": "builtin-ooxml", "cmd": ["builtin"], "rc": 0,
                                 "ok": bool(_readable),
                                 "detail": f"w:ins paragraphs={info['paragraphs_inserted']} "
                                           f"w:del paragraphs={info['paragraphs_deleted']}"
                                           + ("" if _readable else
                                              ("; could not be saved (OUT is missing)"
                                               if not out.exists() else
                                               f"; output is not readable OOXML: {_why}")),
                                 "non_paragraph_changed": info.get("non_paragraph_changed"),
                                 "non_document_parts_changed":
                                     info.get("non_document_parts_changed"),
                                 "warning": info.get("warning")})
            except Exception as e:                              # noqa: BLE001
                attempts.append({"backend": "builtin-ooxml", "cmd": ["builtin"], "rc": None,
                                 "ok": False, "detail": str(e)[:300]})
        last = attempts[-1] if attempts else None
        if not (last and last.get("ok")):
            continue
        # A backend that produced a readable redline is not yet a usable one:
        # Word's own compare can mark a moved paragraph delete+insert, but a
        # backend that cannot diff a paragraph's runs rewrites the WHOLE
        # paragraph for a small edit. Measure the markup against the least a
        # faithful redline needs and prefer the quietest engine: a backend that
        # over-marks hands the pair to the next one, and the best (least marked)
        # result is kept when every backend over-marks.
        fidelity = redline_fidelity(base, revised, out)
        last["fidelity"] = fidelity
        copied = fidelity.get("unmarked_input_copy")
        if copied and not last.get("non_paragraph_changed"):
            # A readable file with NO markup whose text is an INPUT unchanged is
            # not a tracked-changes document: nothing was compared (a no-op
            # compare, or the arguments in the wrong order). Fail the attempt so
            # the next backend is tried and a pair with no usable redline is
            # reported FAILED instead of announced as tracked. A writer that
            # says it could not represent the difference (the built-in writer's
            # non_paragraph_changed table caveat) keeps its documented warning
            # behaviour.
            last["ok"] = False
            last["detail"] = ("the backend wrote a readable .docx with no w:ins/w:del "
                              f"markup for {fidelity['minimal_words']} word(s) of real "
                              f"change: an unmarked copy of the {copied} document is not "
                              "a tracked-changes document")
            continue
        if fidelity.get("under_marked") and not copied:
            # Zero own markup for a pair whose words really differ is not a
            # tracked redline. The old gate rejected only an exact copy of an
            # input, so an empty/partial body was announced as tracked (F34).
            _out_texts = _docx_body_paragraph_texts(out)
            if _out_texts != _docx_body_paragraph_texts(revised):
                last["ok"] = False
                last["detail"] = (
                    "the backend wrote a readable .docx with no w:ins/w:del markup "
                    f"for {fidelity['minimal_words']} word(s) of real change, and its "
                    "body does not reproduce the revised paragraph text")
                continue
        if fidelity["over_marked"]:
            _over = (f"over-marked redline: "
                     f"{fidelity.get('own_marked_words', fidelity['marked_words'])} "
                     f"marked word(s) written by this backend for "
                     f"{fidelity['minimal_words']} word(s) of real change (the "
                     f"backend rewrites whole paragraphs when a run is not plain "
                     f"text)")
            # APPEND: the structural caveat recorded by the writer (e.g. an
            # unmarked table edit) must survive into the manifest/README.
            last["warning"] = "; ".join(x for x in (last.get("warning"), _over) if x)
        # An operator's EXPLICIT choice of backend (`--redline-tool`, or a
        # `--redline-cmd` they wired) is honoured: the numbers are recorded and
        # the caveat is reported, but the chain does not shop for a quieter
        # engine. Under `auto`, the quietest engine wins.
        if not fidelity["over_marked"] or tool != "auto":
            winner = last
            break
        try:
            fd, saved_name = tempfile.mkstemp(prefix="paper-redline-", suffix=".docx")
            os.close(fd)
        except OSError as exc:
            # A temp-dir failure must not abort the pair (or the whole pass):
            # record the failure exactly as the copy failure below does (F171).
            attempts.append({"backend": last.get("backend", tool), "ok": False,
                             "detail": f"the over-marked candidate could not be saved: {exc}"})
            continue
        saved = Path(saved_name)
        try:
            shutil.copyfile(out, saved)
        except OSError as exc:
            # The backend reported success but OUT is gone/unreadable: this
            # function's documented contract is an attempt log, never a raise
            # (F45). Record the failure and leave `winner` unset.
            with contextlib.suppress(OSError):
                saved.unlink()
            attempts.append({"backend": last.get("backend", tool), "ok": False,
                             "detail": f"the over-marked candidate could not be saved: {exc}"})
            continue
        if best is None or fidelity["marked_words"] < best[0]:
            if best is not None:
                with contextlib.suppress(OSError):
                    best[1].unlink()
            best = (fidelity["marked_words"], saved, last)
        else:
            with contextlib.suppress(OSError):
                saved.unlink()
    if winner is None and best is not None:
        # No backend stayed inside the fidelity bar: keep the least-marked one
        # (the last backend's output is already at OUT; restore when needed).
        try:
            shutil.copyfile(best[1], out)
        except OSError as exc:
            # The restore failed: OUT is still the LAST backend's (wrong) file.
            # Setting `winner` here made ok=True and the manifest attribute that
            # file to the least-marked backend. Record the failure and leave
            # `winner` unset so the pair is reported as failed.
            attempts.append({"backend": best[2].get("backend", tool), "ok": False,
                             "detail": f"the least-marked candidate could not be restored: {exc}"})
        else:
            winner = best[2]
            winner["fidelity_selected"] = True
            winner["detail"] = (f"{winner.get('detail') or ''} -- kept as the least-marked of "
                                f"{len(attempts)} over-marking attempt(s) ({best[0]} word(s))"
                                ).strip()
    if best is not None:
        with contextlib.suppress(OSError):
            best[1].unlink()
    if not winner and order:
        # The manifest will say FAILED: do not leave a file at OUT for a later
        # reader to mistake for this pair's redline.
        try:
            out.unlink()
        except OSError:
            pass
    validated, validation_detail = (docx_is_readable(out) if winner else (False, "no output"))
    return {"ok": bool(winner) and bool(validated),
            "tool": (winner or {}).get("backend", tool),
            "attempts": attempts, "validated_ooxml": bool(validated),
            "validation_detail": validation_detail,
            "warning": (winner or {}).get("warning")}


def _md_table_cell(text) -> str:
    """One Markdown table/bullet text: a pipe or newline cannot break the row.

    Escaping only `|` left a literal backslash before a pipe with an EVEN run of
    backslashes, which a reader takes as an escaped backslash followed by a real
    cell separator -- the exact defect the shared p04 helper documents and fixes.
    Normalise the whitespace here (the README's old behaviour) and delegate the
    escaping, so the two writers cannot diverge again (F018).
    """
    return md_table_cell(" ".join(str(text or "").split()))


def _md_code(text) -> str:
    """A Markdown code span for a path, even when it carries a backtick or |."""
    text = " ".join(str(text or "").split())
    # Escape the ESCAPE CHARACTER before the pipe (shared cell rule), or a path
    # containing a literal backslash-pipe (`a\\|b`) becomes `a\\\\|b` and
    # the shared parser reads the pipe as a cell separator (F08).
    escaped = md_table_cell(text)
    run = max((len(m) for m in re.findall(r"`+", escaped)), default=0) + 1
    ticks = "`" * run
    pad = " " if escaped.startswith("`") or escaped.endswith("`") else ""
    return f"{ticks}{pad}{escaped}{pad}{ticks}"


def _redline_version_rows(manifest) -> list:
    """The manifest's version rows that are objects.

    The redline manifest is read back from disk and may be hand-edited; a
    scalar/`null` row used to reach `v.get` and abort the README/report (F11).
    """
    rows = manifest.get("versions") if isinstance(manifest, dict) else None
    return [v for v in rows if isinstance(v, dict)] if isinstance(rows, list) else []


def _redline_comparisons(v) -> list:
    """The comparison rows of one version that are objects (missing -> [])."""
    rows = v.get("comparisons") if isinstance(v, dict) else None
    return [c for c in rows if isinstance(c, dict)] if isinstance(rows, list) else []


def _redline_skipped(v) -> list:
    """The skipped rows of one version that are objects (missing -> [])."""
    rows = v.get("skipped") if isinstance(v, dict) else None
    return [s for s in rows if isinstance(s, dict)] if isinstance(rows, list) else []


def redline_readme(manifest: dict) -> str:
    L = ["# Tracked changes (redlines)", "",
         f"Generated: {manifest['generated']}  |  requested tool: `{manifest['tool']}`", "",
         "Tool chain (first one that works wins):",
         "1. the `docx-compare` MCP tool -- Microsoft Word's OWN comparison engine "
         "(`Word.Application.CompareDocuments`, driven by `docxcompare.sh` through COM "
         "automation) -- when that server is configured on this machine",
         "2. `python-redlines[docxodus]` (through `paper_redlines_adapter.py`, which reports the "
         "interface it used)",
         "3. `docx-trackdiff` (CLI form: `docx-trackdiff OLD NEW OUT`)",
         "4. `--redline-cmd '<json argv with {base} {revised} {out}>'` when you supply one",
         "5. the built-in OOXML word/paragraph-level tracked-changes writer (stdlib only; "
         "unchanged paragraphs are copied verbatim, a changed paragraph carries word-level "
         "w:ins/w:del IN PLACE of its runs -- soft line breaks, tabs and field chars keep their "
         "positions, accepting every change reproduces the revised paragraph and rejecting "
         "every change reproduces the base paragraph).", "",
         "Each row names the backend that actually produced the file; `manifest.json` keeps every "
         "attempt (command, exit code, stderr tail).", "",
         "FIDELITY: every successful attempt is weighed -- the words its w:ins/w:del markup "
         "marks against the least a faithful redline needs for that pair. A backend that marks "
         "an order of magnitude more (it rewrites whole paragraphs when a run is not plain "
         "text, e.g. a Word paragraph carrying `w:lastRenderedPageBreak`) is passed over for "
         "the next one, and the least-marked result is kept when every backend over-marks; "
         "`fidelity` in `manifest.json` carries the numbers, and `over_marked` names the "
         "caveat here.", "",
         "| round | version | source | pair | basis | tool | result |",
         "|---|---|---|---|---|---|---|"]
    for v in _redline_version_rows(manifest):
        for c in _redline_comparisons(v):
            _result = ("skipped (tool=none)" if c.get("skipped")
                       else ("ok" if c.get("ok") else "FAILED"))
            L.append(f"| {v.get('round')} | {v.get('version')} | {c.get('source')} | "
                     f"{_md_code(c.get('base_rel'))} -> {_md_code(c.get('revised_rel'))} | "
                     f"{_md_table_cell(c.get('basis'))} | {c.get('tool') or '-'} | "
                     f"{_result} |")
    L += ["", "`ok` means the backend exited 0 AND the file it wrote is a readable OOXML package "
              "(a zip whose `word/document.xml` parses) -- a text dump, a truncated zip or a "
              "marker file is reported as FAILED.", ""]
    warn_rows = [(v.get("round"), v.get("version"), c)
                 for v in _redline_version_rows(manifest)
                 for c in _redline_comparisons(v) if c.get("warning")]
    if warn_rows:
        L += ["## Caveats on files that were still written", ""]
        for r, vid, c in warn_rows:
            L.append(f"- r{r} {vid} {_md_code(c.get('revised_rel'))} ({c.get('tool')}): "
                     f"{_md_table_cell(c.get('warning'))}")
        L.append("")
    if manifest["notes"]:
        L += ["", "## Notes", ""] + [f"- {n}" for n in manifest["notes"]]
    L += ["", "## Skipped", ""]
    skipped = [(v.get("round"), v.get("version"), s)
               for v in _redline_version_rows(manifest) for s in _redline_skipped(v)]
    if not skipped:
        L.append("- (none)")
    for r, vid, s in skipped:
        L.append(f"- r{r} {vid}: "
                 f"{_md_code(s.get('base_rel') or s.get('revised_rel') or s.get('source'))} "
                 f"-- {_md_table_cell(s.get('reason'))}")
    L.append("")
    return "\n".join(L)


def run_redlines(ctx: Ctx, rounds=None, versions=None, tool: str = "auto",
                 redline_cmd: list = None, quiet: bool = False) -> dict:
    """Generate tracked changes for the requested rounds/versions + manifest.

    `versions=None` means "every candidate of each requested round", which is
    the round's own pool minus the base (M rewrites + N revisions + K
    integrations) -- the set depends on the per-round plan, so it is resolved
    per round rather than from a fixed list.
    """
    rounds = [int(r) for r in (rounds if rounds is not None
                               else range(1, ctx.rounds_count() + 1))]
    versions = None if versions is None else list(versions)
    out_root = ensure_aux_output_root(ctx.root, REDLINE_DIRNAME)
    src_setup = Path(ctx.state.get("source") or ".")
    # The setup source is only a trustworthy baseline while it still matches the
    # manifest recorded at `setup`: the operator may have edited their working
    # copy since then, and a redline against different bytes would misrepresent
    # what actually changed.
    source_sources, source_note = None, None
    if src_setup.is_dir():
        try:
            setup_manifest = (ctx.state.get("source_manifest_raw")
                              or ctx.source_manifest)
            if setup_manifest and manifests_equal(
                    hash_manifest(src_setup, follow_dir_links=True),
                    setup_manifest):
                source_sources = [(src_setup, "", ())]
            else:
                source_note = (f"the setup --source directory {str(src_setup)!r} no longer "
                               f"matches the setup-time manifest (it changed on disk); "
                               f"the 'from-setup-source' comparison was SKIPPED")
        except OSError as e:                                     # noqa: BLE001
            source_note = (f"the setup --source directory {str(src_setup)!r} could not be "
                           f"re-hashed ({e}); the 'from-setup-source' comparison was SKIPPED")
    else:
        source_note = (f"the setup --source directory {str(src_setup)!r} no longer exists; "
                       f"the 'from-setup-source' comparison was SKIPPED")
    manifest = {"generated": utcnow(), "pipeline_root": str(ctx.root), "tool": tool,
                "redline_cmd": redline_cmd,
                "sources": {"from-base": "the round's own base (runs/r<R>_a1/base/)",
                            "from-prerepair": ("a repaired candidate's pre-repair package "
                                               "(a{k}r vs a{k})"),
                            "from-original": "the pristine original (non-revised/)",
                            "from-setup-source": (str(src_setup) if source_sources else
                                                  "MISSING/UNVERIFIED -- comparison SKIPPED "
                                                  "(see notes)")},
                "versions": [], "notes": []}
    if not source_sources:
        manifest["notes"].append(source_note or
                                 f"the setup --source directory {str(src_setup)!r} is unusable; "
                                 f"the 'from-setup-source' comparison was SKIPPED")
    for r in rounds:
        # `all` means every candidate the round REALLY produced: the pool minus
        # the base, plus the integration arms its integrator mask selected (a
        # skipped arm has no corpus, so listing it would only add "not
        # materialized" noise to the manifest).
        round_versions = versions if versions is not None else round_candidate_ids_run(ctx, r)
        for vid in round_versions:
            if not is_fresh_vid(vid):
                continue
            srcs = corpus_sources(ctx, r, vid)
            if not any(s.is_dir() for s, _p, _e in srcs):
                manifest["versions"].append({"round": r, "version": vid,
                                             "status": "not materialized",
                                             "comparisons": [], "skipped": []})
                continue
            entry = {"round": r, "version": vid, "out_dir": f"{REDLINE_DIRNAME}/r{r}_{vid}/",
                     "comparisons": [], "skipped": []}
            if is_repaired_vid(vid):
                # The repair's OWN delta is against the bytes it EDITED (the
                # pre-repair package). It still tracks the round base and the
                # pristine/setup source like every other candidate: in round r>1
                # `a1` is the previous champion, NOT the pristine original.
                _prev = repaired_from_vid(vid)
                # The third tuple element is a FAILURE note, not a caption: a
                # non-None value SKIPS the comparison (see the loop below), so a
                # descriptive string here silently skipped the repaired
                # candidate's own `a{k}r vs a{k}` redline in every round.
                sources = [("from-prerepair", corpus_sources(ctx, r, _prev), None),
                           ("from-base", corpus_sources(ctx, r, A1_ID), None),
                           ("from-original", [(ctx.pristine, "", ())], None),
                           ("from-setup-source", source_sources or [(ctx.pristine, "", ())],
                            None if source_sources
                            else "setup source path missing; comparison SKIPPED")]
            else:
                sources = [("from-base", corpus_sources(ctx, r, A1_ID), None),
                           ("from-original", [(ctx.pristine, "", ())], None),
                           ("from-setup-source", source_sources or [(ctx.pristine, "", ())],
                            None if source_sources
                            else "setup source path missing; comparison SKIPPED")]
            for label, base_sources, note in sources:
                if not any(s.is_dir() for s, _p, _e in base_sources):
                    entry["skipped"].append({"source": label, "reason": "no base corpus"})
                    continue
                if note:
                    entry["skipped"].append({"source": label, "reason": note})
                    # Do not ALSO write comparisons under a label reported as
                    # skipped: the readme would say the source was skipped while
                    # listing its files as written against a different baseline
                    # (F110).
                    continue
                unreadable_base, unreadable_cand = [], []
                pairs, unmatched_base, unmatched_cand = match_docx_pairs(
                    base_sources, srcs, base_problems=unreadable_base,
                    cand_problems=unreadable_cand)
                # A file that could not be read is NOT an absent counterpart: name
                # the real reason and suppress the false "no corresponding .docx"
                # row for it (F173).
                unreadable_base_rels = {p["rel"] for p in unreadable_base}
                unreadable_cand_rels = {p["rel"] for p in unreadable_cand}
                for rel in unmatched_base:
                    if rel in unreadable_base_rels:
                        continue
                    entry["skipped"].append({"source": label, "base_rel": rel,
                                             "reason": "no corresponding .docx in the revised "
                                                       "package"})
                for rel in unmatched_cand:
                    if rel in unreadable_cand_rels:
                        continue
                    entry["skipped"].append({"source": label, "revised_rel": rel,
                                             "reason": "new .docx with no counterpart in this "
                                                       "source"})
                for prob in unreadable_base:
                    entry["skipped"].append({"source": label, "base_rel": prob["rel"],
                                             "reason": "unreadable trackable file (not "
                                                       f"compared): {prob['error']}"})
                for prob in unreadable_cand:
                    entry["skipped"].append({"source": label, "revised_rel": prob["rel"],
                                             "reason": "unreadable trackable file (not "
                                                       f"compared): {prob['error']}"})
                for pair in pairs:
                    out = out_root / f"r{r}_{vid}" / label / pair["cand_rel"]
                    if tool == "none":
                        # A redline from an EARLIER invocation may still sit at
                        # OUT; publication copies that directory with no manifest
                        # check, so a skipped row must not leave it behind.
                        try:
                            out.unlink()
                        except OSError:
                            pass
                        entry["comparisons"].append({
                            "source": label, "base_rel": pair["base_rel"],
                            "revised_rel": pair["cand_rel"], "basis": pair["basis"],
                            # A skipped row is never reusable as a difference
                            # track; record the pair digests and say so.
                            "base_digest": pair.get("base_digest"),
                            "cand_digest": pair.get("cand_digest"),
                            "reusable": False,
                            "out": out.relative_to(ctx.root).as_posix(),
                            "tool": None, "ok": False, "skipped": True,
                            "reason": "tool=none: only the manifest/report was requested",
                            "attempts": []})
                        continue
                    else:
                        try:
                            result = redline_one_pair(tool, redline_cmd, pair["base_path"],
                                                      pair["cand_path"], out)
                        except Exception as e:                    # noqa: BLE001
                            # One pair's unexpected failure must not lose the
                            # attempts already collected: record it as this
                            # pair's failed attempt and continue (F171).
                            result = {"ok": False, "tool": None,
                                      "attempts": [{"backend": tool, "ok": False,
                                                    "detail": f"{type(e).__name__}: {e}"[:300]}],
                                      "validated_ooxml": False,
                                      "validation_detail": "no output", "warning": None}
                    entry["comparisons"].append({
                        "source": label, "base_rel": pair["base_rel"],
                        "revised_rel": pair["cand_rel"], "basis": pair["basis"],
                        # The pair's two content digests: recorded so a LATER
                        # pass (the difference-tracking reuse) can prove the
                        # redline it copies really is the redline of THESE two
                        # documents before it is presented as one.
                        "base_digest": pair.get("base_digest"),
                        "cand_digest": pair.get("cand_digest"),
                        "out": out.relative_to(ctx.root).as_posix(),
                        "tool": result["tool"] if result["ok"] else None,
                        "ok": bool(result["ok"]), "attempts": result["attempts"],
                        "validated_ooxml": bool(result.get("validated_ooxml")),
                        "validation_detail": result.get("validation_detail"),
                        "warning": result.get("warning")})
                    if not quiet:
                        print(f"  [redline] r{r}_{vid}: {pair['cand_rel']} <- {label} "
                              + (f"({result['tool']})" if result["ok"] else "FAILED"))
            ok_n = sum(1 for c in entry["comparisons"] if c["ok"])
            entry["status"] = (f"{ok_n}/{len(entry['comparisons'])} written"
                               if entry["comparisons"] else "no .docx pairs")
            manifest["versions"].append(entry)
    # ACCUMULATE across invocations: the round close calls this once per round,
    # and a fresh manifest erased every earlier round's rows (while their files
    # stayed on disk), so the tracking pass could not reuse them (F253).
    try:
        _prev = read_json(out_root / "manifest.json") or {}
    except (OSError, ValueError):
        _prev = {}
    # One non-dict entry (a corrupted/merged/hand-edited manifest, or a
    # `versions` value that is an object rather than a list) crashed the
    # accumulation below with AttributeError from a pass whose product is only an
    # audit aid (F018). Drop such entries as stale ONCE, at read time.
    _prev_versions_raw = _prev.get("versions") if isinstance(_prev, dict) else None
    _prev_versions = [v for v in
                      (_prev_versions_raw if isinstance(_prev_versions_raw, list) else [])
                      if isinstance(v, dict)]

    def _coerce_round(value):
        try:
            return int(value or 0)
        except (TypeError, ValueError, OverflowError):
            # A stored `Infinity` round (1e400 in a hand-edited/manifest file)
            # is unusable like a string: drop the row as stale (F08).
            return None

    # A stored row with a non-numeric `round` is malformed, not a reason to
    # abort the whole redline pass: drop it as stale (and normalize a numeric
    # string so the accumulation key matches the current int round).
    _clean_prev = []
    for v in _prev_versions:
        round_no = _coerce_round(v.get("round"))
        if round_no is None:
            continue
        v = dict(v, round=round_no, version=str(v.get("version") or ""))
        _clean_prev.append(v)
    _prev_versions = _clean_prev
    _prev_map = {(v.get("round"), v.get("version")): v for v in _prev_versions}
    # A "not materialized" placeholder must not REPLACE a stored entry whose
    # comparisons were really produced (a temporarily absent source dir).
    _drop = set()
    for _v in manifest["versions"]:
        _key = (_v.get("round"), _v.get("version"))
        _old = _prev_map.get(_key)
        if str(_v.get("status") or "") == "not materialized" and _old \
                and (_old.get("comparisons") or []):
            _drop.add(_key)
    if _drop:
        manifest["versions"] = [v for v in manifest["versions"]
                                if (v.get("round"), v.get("version")) not in _drop]
    _new_keys = {(v.get("round"), v.get("version")) for v in manifest["versions"]}
    _kept = [v for v in _prev_versions
             if (v.get("round"), v.get("version")) not in _new_keys]
    if _kept:
        manifest["versions"] = _kept + manifest["versions"]
        manifest["versions"].sort(key=lambda v: (int(v.get("round") or 0),
                                                 str(v.get("version") or "")))
    write_json_atomic(out_root / "manifest.json", manifest)
    write_text_atomic(out_root / "README.md", redline_readme(manifest))
    return manifest


def cmd_redline(args) -> None:
    ctx = Ctx(Path(args.root).resolve(),
              strict_venue=bool(getattr(args, "strict_venue", False)))
    # A pipeline root has a config/state; an apparent root produced by a typo
    # (or an empty directory) is refused instead of answered with an empty
    # manifest and exit 0.
    ctx.load()
    with ctx.lock("redline"):
        _cmd_redline_locked(ctx, args)


def _cmd_redline_locked(ctx: Ctx, args) -> None:
    cmd_template = None
    if args.redline_cmd:
        try:
            cmd_template = json.loads(args.redline_cmd)
        except ValueError:
            die("--redline-cmd must be a JSON argv list", code=2)
        if (not isinstance(cmd_template, list) or not cmd_template
                or not all(isinstance(tok, str) and tok for tok in cmd_template)):
            die("--redline-cmd must be a non-empty JSON argv list of strings with "
                "{base}/{revised}/{out}", code=2)
    if args.round is not None and int(args.round) < 1:
        die(f"--round takes a 1-based round number, got {args.round!r}", code=2)
    if args.round is not None and int(args.round) > ctx.rounds_count():
        die(f"--round {int(args.round)} does not exist: this pipeline root is configured "
            f"with {ctx.rounds_count()} round(s) (rounds are 1-based)", code=2)
    rounds = [int(args.round)] if args.round else None
    versions = (None if args.version == "all"
                else [v.strip() for v in str(args.version).split(",") if v.strip()])
    if versions is not None and not all(is_fresh_vid(v) for v in versions):
        bad = [v for v in versions if not is_fresh_vid(v)]
        die(f"--version takes a round-local candidate version id or a comma-separated list of "
            f"them (the round's own plan decides which exist: a1/wstruct1../a2../i1..), or 'all'; "
            f"got {', '.join(bad)}", code=2)
    print(f"[redline] root={ctx.root} tool={args.tool} rounds={rounds or 'all'} "
          f"versions={versions or 'all candidates of each round'}")
    manifest = run_redlines(ctx, rounds=rounds, versions=versions, tool=args.tool,
                            redline_cmd=cmd_template)
    # A requested version that was never materialized produces ZERO comparison
    # rows, so fail_n stayed 0 and `redline --version wstruct99` printed "0 failed"
    # and exited 0 -- an operator could not tell a real run from one that did
    # nothing (F034). The version must exist in at least one selected round.
    selected_rounds = set(rounds) if rounds is not None else None

    def _selected(v):
        # Without --round every stored row is part of the run's view (including
        # a legacy row that carries no `round`); with --round only that round.
        return selected_rounds is None or v.get("round") in selected_rounds

    # The manifest ACCUMULATES across invocations, so a `--round 2` run must not
    # report (or exit 4 for) a stored failure from another round (F37).
    ok_n = sum(1 for v in _redline_version_rows(manifest) if _selected(v)
               for c in _redline_comparisons(v) if c.get("ok"))
    fail_n = sum(1 for v in _redline_version_rows(manifest) if _selected(v)
                 for c in _redline_comparisons(v)
                 if not c.get("ok") and not c.get("skipped"))
    have_versions = {(v.get("round"), str(v.get("version")))
                     for v in _redline_version_rows(manifest)
                     if _selected(v)
                     and str(v.get("status") or "") != "not materialized"}
    missing_versions = ([vid for vid in versions
                         if not any(ver == vid for _r, ver in have_versions)]
                        if versions is not None else [])
    skip_n = sum(1 for v in _redline_version_rows(manifest) if _selected(v)
                 for c in _redline_comparisons(v) if c.get("skipped"))
    warn_n = sum(1 for v in _redline_version_rows(manifest) if _selected(v)
                 for c in _redline_comparisons(v) if c.get("warning"))
    print(f"[redline] {ok_n} tracked-changes docx written, {fail_n} failed"
          + (f", {skip_n} skipped (tool=none)" if skip_n else "")
          + (f", {warn_n} with caveats (see README)" if warn_n else ""))
    if missing_versions:
        print(f"[redline] {len(missing_versions)} requested version(s) were never materialized "
              f"in the selected round(s): {', '.join(missing_versions)}")
    print(f"[redline] manifest: {ctx.root / REDLINE_DIRNAME / 'manifest.json'}")
    print(f"[redline] summary:  {ctx.root / REDLINE_DIRNAME / 'README.md'}")
    if (fail_n or missing_versions) and args.tool != "none":
        sys.exit(4)
