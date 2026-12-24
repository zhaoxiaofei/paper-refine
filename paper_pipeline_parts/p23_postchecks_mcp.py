# -*- coding: utf-8 -*-
# Part 23/32 of the pipeline -- the MCP stdio client and the visual
# render chain, split out of p06_postchecks (which had grown to 10,172 lines
# after the F083/F084 seed/render gates, over the project's 10,000-line cap).
# Executed by the loader, in order, in the loader's own module globals; the
# functions here are called at run time, after every part has loaded.
from __future__ import annotations

def mcp_stdio_tool_call(spec: dict, tool: str, arguments: dict,
                        timeout: float = 300) -> dict:
    """Drive one configured MCP stdio server for ONE tool call, then stop it.

    Minimal newline-delimited JSON-RPC: `initialize` ->
    `notifications/initialized` -> `tools/call`. The orchestrator seeds the
    venue-template renders itself, so it drives the operator's docx-converter
    MCP tool directly (Microsoft Word through PowerShell interop) instead of
    silently falling back to a lower-fidelity shim. This is the ORCHESTRATOR's
    own render chain; the agent prompts put `docx2pdf.sh` first.
    """
    argv = [str(spec.get("command") or ""), *[str(a) for a in spec.get("args") or []]]
    if not argv[0]:
        return {"ok": False, "error": "the MCP server entry names no command"}
    launch_env = None
    if spec.get("env"):
        launch_env = dict(os.environ, **{str(k): str(v) for k, v in spec["env"].items()})
    launch_cwd = spec.get("cwd") or None
    try:
        # Its OWN process group: a timeout must kill the whole chain
        # (bash -> PowerShell -> Word), not only the node wrapper (F29).
        # BINARY pipes: the line/queue caps below promise BYTES, but a text
        # stream counts characters, so a multibyte line could hold ~4x the
        # documented bound (and `readline(n)` bounded characters). Decode each
        # framed line after reading it. Keep the stream BUFFERED (`bufsize=-1`):
        # an unbuffered raw stream implements `readline` with one `read(1)` per
        # byte, so a few MiB reply took seconds and a flooding server could not
        # be classified inside the protocol timeout.
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=-1,
                                env=launch_env, cwd=launch_cwd,
                                **_render_popen_kwargs())
    except OSError as e:
        return {"ok": False, "error": f"the MCP server would not start: {e}"}
    # A misbehaving MCP server must not grow memory without bound: queue only a
    # bounded number of lines/bytes and record a flood instead of blocking the
    # producer or allocating until OOM (the 2026-10-28 audit's F80).
    MAX_MCP_LINES = 4096
    # The bundled MCP servers allow 4 MiB per stream (maxBuffer); a
    # smaller cap turned a valid large JSON-RPC reply into a false
    # "did not answer within Ns" timeout.
    MAX_MCP_LINE_BYTES = 4 << 20
    MAX_MCP_QUEUED_BYTES = 8 << 20      # TOTAL bytes waiting in the queue
    MAX_MCP_STDERR_KEEP = 4096          # per-line tail kept for the error report
    # A valid JSON-RPC reply may be up to the 4 MiB line budget (F109), so the
    # line cap alone no longer identifies a flood: 2 MiB of non-JSON chatter
    # sat under it, was skipped by wait_for(), and surfaced as a bogus timeout
    # (F80). Bound the junk and the total stderr separately.
    MAX_MCP_JUNK_BYTES = 1 << 20
    MAX_MCP_STDERR_TOTAL = 1 << 20
    lines = queue.Queue(maxsize=MAX_MCP_LINES)
    queued_bytes = [0]
    junk_bytes = [0]
    stderr_bytes = [0]
    queue_lock = threading.Lock()
    flooded = threading.Event()
    oversized = threading.Event()
    stderr_flooded = threading.Event()
    err_tail = deque(maxlen=6)

    def pump(stream) -> None:
        try:
            while True:
                raw = stream.readline(MAX_MCP_LINE_BYTES + 1)
                if not raw:
                    break
                if len(raw) > MAX_MCP_LINE_BYTES:
                    # Stop reading: the reply itself is over budget, and
                    # waiting for more only turns this into a timeout.
                    oversized.set()
                    flooded.set()
                    break
                line = raw.decode("utf-8", "replace")
                with queue_lock:
                    # The queue budget is a BYTE budget too (F71): `len(line)`
                    # counts characters, so a multibyte payload could queue
                    # ~4x the documented bound before `flooded` was set.
                    if queued_bytes[0] + len(raw) > MAX_MCP_QUEUED_BYTES:
                        flooded.set()
                        continue
                    try:
                        lines.put_nowait(line)
                    except queue.Full:
                        flooded.set()
                    else:
                        queued_bytes[0] += len(raw)
        finally:
            try:
                lines.put_nowait(None)
            except queue.Full:
                pass
            with contextlib.suppress(OSError, ValueError):
                stream.close()

    def pump_err(stream) -> None:
        try:
            while True:
                raw = stream.readline(MAX_MCP_LINE_BYTES + 1)
                if not raw:
                    break
                if len(raw) > MAX_MCP_LINE_BYTES:
                    stderr_flooded.set()
                    continue
                stderr_bytes[0] += len(raw)
                if stderr_bytes[0] > MAX_MCP_STDERR_TOTAL:
                    stderr_flooded.set()
                    continue
                err_tail.append(raw.decode("utf-8", "replace")[-MAX_MCP_STDERR_KEEP:])
        except (OSError, ValueError):
            pass
        finally:
            with contextlib.suppress(OSError, ValueError):
                stream.close()

    out_reader = threading.Thread(target=pump, args=(proc.stdout,), daemon=True)
    out_reader.start()
    err_reader = threading.Thread(target=pump_err, args=(proc.stderr,), daemon=True)
    err_reader.start()

    def stop_tree() -> None:
        """Kill the server AND its grandchildren (F29)."""
        if os.name == "nt":
            if proc.poll() is None:
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                   capture_output=True, timeout=30)
                with contextlib.suppress(OSError):
                    proc.kill()
        else:
            # Give the server a chance to run its OWN tree kill first (F042):
            # runFile's wrapper is in its own session, so killpg alone reached
            # only the node server and left bash -> PowerShell -> Word alive.
            # SIGTERM triggers the server's handler, which kills every active
            # child tree (including the recorded Windows pids) before exiting.
            with contextlib.suppress(OSError, ProcessLookupError, PermissionError):
                proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=2)
            # killpg by the WRAPPER's pid works even after the wrapper exited:
            # start_new_session made that pid the group id. It is the backstop
            # for a server that ignored SIGTERM.
            with contextlib.suppress(OSError, ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)
            with contextlib.suppress(OSError):
                proc.kill()

    def failure(prefix: str) -> dict:
        """`prefix` plus what the SERVER itself said, when saying nothing.

        The handshake used to discard the server's stderr, so a server that
        died on startup (a missing npm dependency -- the 2026-10-14 state of
        the docx-compare/docx-converter copies) surfaced as the bare "did not
        answer initialize()". One bounded wait drains the pipe, and the tail
        travels into the manifest, so the operator sees the real error.
        """
        # Stop the tree BEFORE the 2-second drain: waiting first let a
        # grandchild (bash -> PowerShell -> Word) keep running and writing for
        # the whole diagnostic window (F29).
        stop_tree()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=2)
        time.sleep(0.05)
        text = "".join(err_tail).strip().replace("\n", " | ")
        bits = [prefix]
        if proc.returncode is not None:
            bits.append(f"the server exited with code {proc.returncode}")
        if text:
            bits.append(f"stderr: {text[-300:]}")
        if oversized.is_set():
            bits.append(f"the server's stdout line exceeded the "
                        f"{MAX_MCP_LINE_BYTES}-byte budget; the reply was "
                        f"dropped")
        elif flooded.is_set():
            bits.append("the server flooded its stdout; excess output was dropped")
        if stderr_flooded.is_set():
            bits.append("the server flooded its stderr; excess output was dropped")
        return {"ok": False, "error": "; ".join(bits)}

    def send(obj: dict) -> None:
        proc.stdin.write((json.dumps(obj) + "\n").encode("utf-8"))
        proc.stdin.flush()

    def wait_for(rid: int, deadline: float):
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                line = lines.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                continue
            if line is None:
                return None
            with queue_lock:
                if queued_bytes[0]:
                    # Release the same BYTE cost pump() charged. Valid UTF-8
                    # re-encodes to the framed length; the replacement char is
                    # 3 bytes, so an invalid byte is over-released, never under.
                    queued_bytes[0] = max(
                        0, queued_bytes[0] - len(line.encode("utf-8")))
            line = line.strip()
            if not line.startswith("{"):
                # Log lines before the reply are tolerated; a megabyte of them
                # is a flooded stream, not a slow server (F80).
                junk_bytes[0] += len(line)
                if junk_bytes[0] > MAX_MCP_JUNK_BYTES:
                    flooded.set()
                    return None
                continue
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError):
                # A deeply nested line raises RecursionError, not ValueError:
                # letting it escape crashed the orchestrator mid-render instead
                # of degrading to the next backend with a recorded error (F072).
                #
                # A malformed line that happens to start with `{` was skipped
                # WITHOUT charging junk_bytes, so a server flooding unterminated
                # objects bypassed the 1 MiB flooded-stream budget (F30).
                junk_bytes[0] += len(line)
                if junk_bytes[0] > MAX_MCP_JUNK_BYTES:
                    flooded.set()
                    return None
                continue
            # JSON-RPC ids are per DIRECTION: a legal server->client REQUEST
            # (e.g. `ping`) may carry the same id as our tools/call. Only a
            # RESPONSE -- no `method`, and a result or error -- answers us
            # (F044).
            if (isinstance(msg, dict) and "method" not in msg
                    and ("result" in msg or "error" in msg)
                    and msg.get("id") == rid):
                return msg

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                         "clientInfo": {"name": "paper_refine_pipeline", "version": VERSION}}})
        init = wait_for(1, time.monotonic() + min(float(timeout), 60.0))
        if init is None:
            return failure("the MCP server did not answer initialize()")
        if init.get("error"):
            return {"ok": False, "error": f"initialize() failed: {init['error']}"}
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": tool, "arguments": arguments}})
        rep = wait_for(2, time.monotonic() + float(timeout))
        if rep is None:
            return failure(f"the MCP tool {tool} did not answer within {int(timeout)}s")
        if rep.get("error"):
            return {"ok": False, "error": f"the MCP tool {tool} failed: {rep['error']}"}
        out = {"ok": True, "result": rep.get("result") or {}}
        # The stderr pump is a separate thread: on a spawned test server that
        # writes its flood and then exits, this thread may not have run yet
        # when the reply arrives, so the warning was lost (R04). Give only the
        # already-terminating readers a short grace; a live server's open
        # stderr is not waited for.
        if proc.poll() is not None:
            err_reader.join(timeout=1.0)
        else:
            err_reader.join(timeout=0.05)
        flood_warnings = []
        if flooded.is_set():
            flood_warnings.append("the server flooded its stdout; excess output was dropped")
        if stderr_flooded.is_set():
            flood_warnings.append("the server flooded its stderr; excess output was dropped")
        if flood_warnings:
            out["warnings"] = flood_warnings
        return out
    except (BrokenPipeError, ConnectionResetError) as e:
        # A server that died before/while initialize was written makes send()
        # raise BrokenPipeError. The broad OSError branch returned a bare
        # "Broken pipe" and BYPASSED failure(), losing the server's own stderr
        # and exit code -- the diagnostic this handshake exists to keep (F104).
        return failure(f"the MCP server closed its stdin ({type(e).__name__})")
    except (OSError, ValueError, RecursionError) as e:                  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    finally:
        with contextlib.suppress(OSError):
            proc.stdin.close()
        stop_tree()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        for _reader in (out_reader, err_reader):
            with contextlib.suppress(Exception):
                _reader.join(timeout=1.0)
        for _stream in (proc.stdout, proc.stderr):
            with contextlib.suppress(OSError, ValueError):
                _stream.close()


def mcp_convert_docx_to_pdf(spec: dict, docx: Path, timeout: float = 300) -> dict:
    """Convert one DOCX through the operator's docx-converter MCP tool.

    The tool writes `<stem>.pdf` NEXT TO the file it is handed, so callers pass
    a disposable copy and read-only inputs never change.
    """
    rep = mcp_stdio_tool_call(spec, DOCX_MCP_TOOL, {"docxPath": str(docx)}, timeout=timeout)
    if not rep.get("ok"):
        return rep
    result = rep.get("result")
    if not isinstance(result, dict):
        # A truthy non-object result (a list/string) is a protocol violation:
        # `.get` used to raise AttributeError and abort the render fallback.
        return {"ok": False,
                "error": f"the MCP tool returned a non-object result "
                         f"({type(result).__name__}); no PDF was produced"}
    if result.get("isError"):
        # `content` is JSON from a foreign server; a scalar/object member is a
        # protocol violation and must become an empty error text, not the
        # iterable the join aborts on (F07).
        content = result.get("content")
        content = content if isinstance(content, list) else []
        text = " ".join(str(c.get("text") or "") for c in content
                        if isinstance(c, dict))
        return {"ok": False, "error": f"the MCP tool reported an error: {text[:200]}"}
    pdf = Path(docx).with_suffix(".pdf")
    if pdf.is_symlink() or not pdf.is_file() or pdf.stat().st_size == 0:
        return {"ok": False,
                "error": f"the MCP tool returned success but wrote no regular PDF next to "
                         f"{Path(docx).name}"}
    return {"ok": True, "pdf": pdf}


def docx_compare_mcp_spec() -> dict:
    """The configured `docx-compare` MCP server entry, {} when it is unusable.

    Being configured is not enough: the entry has to name a command that is
    still on this machine (the same probe `mcp_server_configured` applies). An
    empty dict sends the redline chain to its next backend and is reported in
    the manifest, so a missing server is never mistaken for a failed compare.
    """
    if not mcp_server_configured(DOCX_COMPARE_MCP_SERVER):
        return {}
    spec = mcp_server_spec(DOCX_COMPARE_MCP_SERVER)
    cmd = str(spec.get("command") or "")
    if not cmd:
        return {}
    # `~` IS expanded here, like the sibling probe in `mcp_server_configured`:
    # a home-relative command used to read as "not installed" and silently
    # vanish from the redline chain.
    present = (Path(os.path.expanduser(cmd)).exists() if cmd.startswith(("/", "~"))
               else bool(shutil.which(cmd)))
    return spec if present else {}


def mcp_compare_docx(spec: dict, base: Path, revised: Path, out: Path,
                     timeout: float = 900) -> dict:
    """Write a Word-native tracked-changes redline through the compare MCP tool.

    The tool drives `docxcompare.sh` -> PowerShell -> `Word.Application
    .CompareDocuments`; it is handed the real base/revised paths and an explicit
    output path (`<pipeline-managed auxiliary>.docx`), never an input path as its
    output. Success is "the tool answered AND `out` is a readable OOXML package"
    -- the same bar every other redline backend is held to.
    """
    rep = mcp_stdio_tool_call(spec, DOCX_COMPARE_MCP_TOOL,
                              {"originalPath": str(base), "revisedPath": str(revised),
                               "outputPath": str(out)}, timeout=timeout)
    if not rep.get("ok"):
        return {"ok": False, "error": rep.get("error")}
    result = rep.get("result")
    if not isinstance(result, dict):
        return {"ok": False,
                "error": f"the MCP tool returned a non-object result "
                         f"({type(result).__name__}); no redline was produced"}
    if result.get("isError"):
        # A scalar/object `content` member is a protocol violation: report the
        # failed backend instead of iterating it and aborting the fallback (F07).
        content = result.get("content")
        content = content if isinstance(content, list) else []
        text = " ".join(str(c.get("text") or "") for c in content
                        if isinstance(c, dict))
        return {"ok": False, "error": f"the MCP tool reported an error: {text[:300]}"}
    if out.is_symlink() or not out.is_file() or out.stat().st_size == 0:
        return {"ok": False,
                "error": f"the MCP tool returned success but wrote no regular output at {out}"}
    ok_docx, detail = docx_is_readable(out)
    if not ok_docx:
        return {"ok": False,
                "error": f"the MCP tool returned success but {out} is not a readable "
                         f"DOCX ({detail})"}
    return {"ok": True}


def visual_renderer_choices() -> list:
    """Every usable DOCX->PDF renderer, in the ORCHESTRATOR's own order.

    The operator's docx-converter MCP tool comes FIRST (Microsoft Word through
    PowerShell interop, the highest-fidelity renderer); `docx2pdf.sh` -- the
    script that MCP tool drives internally, and the converter the agent prompts
    tell an agent to run first -- is the fallback when the server is not
    installed or cannot start, and LibreOffice is the last resort.

    This is the orchestrator's render chain (venue-template renders, PDF
    staging), not the agents' route order: the prompts put `docx2pdf.sh` first.
    """
    out = []
    if mcp_server_configured(DOCX_MCP_SERVER):
        spec = mcp_server_spec(DOCX_MCP_SERVER)
        cmd = str(spec.get("command") or "")
        present = (Path(os.path.expanduser(cmd)).exists() if cmd.startswith(("/", "~"))
                   else bool(shutil.which(cmd)))
        if cmd and present:
            out.append((f"mcp:{DOCX_MCP_SERVER}", spec))
    here = Path(__file__).resolve().parent
    for cand in (here / "docx2pdf.sh", shutil.which("docx2pdf.sh")):
        if cand and Path(cand).is_file() and os.access(str(cand), os.X_OK):
            out.append(("word", Path(cand)))
            break
    for exe in ("soffice", "libreoffice"):
        p = shutil.which(exe)
        if p:
            out.append(("libreoffice", Path(p)))
            break
    return out


def _pdf_page_count(pdf: Path):
    """The PDF's page count, or None when pdfinfo could not determine it.

    Zero is a REAL, invalid page count (a PDF with no pages); it must not be
    conflated with "unknown" (no pdfinfo), which is why the old `return 0`
    let a zero-page render pass as successful (F69).
    """
    exe = shutil.which("pdfinfo")
    if exe:
        try:
            out = subprocess.run([exe, str(pdf)], capture_output=True, timeout=60).stdout
            m = re.search(rb"^Pages:\s*(\d+)", out or b"", re.M)
            if m:
                return int(m.group(1))
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _child_output(raw) -> str:
    """A child process's stdout/stderr as text, never fatal on a non-UTF-8 locale.

    The renderers this pipeline drives are Windows-interop shims; their
    diagnostics arrive in the console's own code page, and decoding those as
    strict UTF-8 must not turn a rendered PDF into a failed session.
    """
    if isinstance(raw, bytes):
        return raw.decode("utf-8", "replace")
    return raw or ""


def _page_png_names(out_dir: Path, stem: str) -> list:
    """The page PNGs pdftoppm wrote for `stem`, in PAGE order.

    `stem` is matched literally (a stem like `Papers[1]` is not a glob
    character class), and the trailing page number sorts numerically so
    page-10 follows page-2.
    """
    def key(name: str):
        m = re.search(r"-(\d+)\.png$", name)
        return (int(m.group(1)) if m else 10 ** 9, name)
    # EXACT `stem-<page>.png`: the old prefix test also kept another document's
    # pages when `main.tex` and `main.docx` shared an output directory
    # (`main-docx-1.png`), mixing two documents into one visual pass.
    pat = re.compile(r"^" + re.escape(stem) + r"-\d+\.png$")
    return sorted((p.name for p in Path(out_dir).iterdir()
                   if p.is_file() and pat.match(p.name)), key=key)


def _render_popen_kwargs() -> dict:
    """Run the renderer in its own process group (timeout must kill the tree)."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_render_tree(proc) -> None:
    """Kill a timed-out Word/LibreOffice renderer AND its grandchildren."""
    if os.name == "nt":
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
    else:
        with contextlib.suppress(OSError, ProcessLookupError, PermissionError):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    with contextlib.suppress(OSError):
        proc.kill()


def _kill_recorded_windows_pids(pid_file) -> None:
    """Kill the Windows pids a Word converter recorded for THIS render.

    WSL's ``os.killpg`` reaches the Linux side only: the Word/COM server the
    PowerShell started is a WINDOWS process and survives it, so a timed-out
    conversion leaves ``WINWORD.EXE`` running and poisons every later render
    (the 2026-11-24 baseline stall left a dozen orphans, and each killed run
    added more).  ``docx2pdf.sh`` writes the pids it started to
    ``DOCX_MCP_WINDOWS_PID_FILE`` before and just after it creates its Word
    instance, so kill exactly those and never a Word instance we did not start.
    """
    try:
        text = Path(str(pid_file)).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return
    exe = shutil.which("taskkill.exe") or shutil.which("taskkill")
    if not exe:
        return
    for raw in text.split():
        pid = raw.strip()
        if not pid.isdigit():
            continue
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run([exe, "/F", "/T", "/PID", pid],
                           capture_output=True, timeout=30)


def _run_render_subprocess(argv, timeout, cwd=None, env=None):
    """`subprocess.run` with a timeout that kills the renderer's whole tree.

    stdout/stderr are drained through capped reader threads while the renderer
    runs. The old version pointed both streams at unbounded TemporaryFiles and
    checked their size only after `proc.wait` returned, so a renderer driven by
    an untrusted package could fill the temp volume for the whole timeout even
    though the docstring promised a bounded output (F110). Crossing the cap now
    kills the process group immediately and raises ToolOutputOverBudget.
    """
    cap = MAX_TOOL_OUTPUT_BYTES
    proc = subprocess.Popen(
        [str(a) for a in argv], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL, cwd=cwd, env=env, **_render_popen_kwargs())
    over_budget = threading.Event()
    buffers = {}

    def _pump(pipe, key):
        chunks, total = [], 0
        try:
            while True:
                chunk = pipe.read(65536)
                if not chunk:
                    break
                before = total
                total += len(chunk)
                if total <= cap:
                    chunks.append(chunk)
                else:
                    keep = cap + 1 - before
                    if keep > 0:
                        chunks.append(chunk[:keep])
                    over_budget.set()
                    _kill_render_tree(proc)
        except (OSError, ValueError):
            pass
        finally:
            buffers[key] = b"".join(chunks)
            try:
                pipe.close()
            except OSError:
                pass

    readers = [threading.Thread(target=_pump, args=(proc.stdout, "out"), daemon=True),
               threading.Thread(target=_pump, args=(proc.stderr, "err"), daemon=True)]
    for thread in readers:
        thread.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_render_tree(proc)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=30)              # reap; never leave a zombie
    # One SHARED deadline: joining each reader in turn multiplied the bound by
    # the number of pipes a descendant could keep open.
    deadline = time.monotonic() + 10
    for thread in readers:
        thread.join(timeout=max(0.0, deadline - time.monotonic()))
    for thread, pipe in zip(readers, (proc.stdout, proc.stderr)):
        if thread.is_alive():
            # Never close a pipe a live reader still owns: BufferedReader.close
            # waits on the reader's lock, so a descendant that escaped the
            # process group and still holds the pipe made this block forever
            # after the timeout. The daemon reader exits at EOF/process exit.
            continue
        with contextlib.suppress(OSError):
            pipe.close()
    out_b = buffers.get("out", b"")
    err_b = buffers.get("err", b"")
    if over_budget.is_set() or len(out_b) > cap or len(err_b) > cap:
        raise ToolOutputOverBudget(
            f"renderer output over {cap} bytes "
            f"(stdout={len(out_b)}, stderr={len(err_b)})")
    if timed_out:
        raise subprocess.TimeoutExpired(str(argv[0]), timeout)
    out = out_b.decode("utf-8", "replace")
    err = err_b.decode("utf-8", "replace")
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _render_output_body_problem(path: Path) -> str:
    """'' when a renderer's PDF carries content between header and trailer.

    A signature-only stub (`%PDF-1.4\n%%EOF\n`) has both markers and no body;
    it is not a render even though it is, structurally, a "complete signature".
    """
    try:
        size = path.stat().st_size
        # A bounded HEAD supplies the body, a bounded TAIL the trailer: a valid
        # PDF over 4 MiB keeps its %%EOF at the end (F098).
        limit = min(size, 4 * 1024 * 1024)
        tail_limit = min(size, 64 * 1024)
        with path.open("rb") as fh:
            data = fh.read(limit)
            if size > limit:
                fh.seek(max(0, size - tail_limit)); tail = fh.read(tail_limit)
            else:
                tail = data
    except OSError as e:
        return f"{type(e).__name__}: {e}"
    _nl = data.find(b"\n")
    _after = data[_nl + 1:] if _nl >= 0 else b""
    # For a small file `tail` IS `data`, so measure the trailer in `_after`.
    _src = _after if size <= limit else tail
    _eof = _src.rfind(b"%%EOF")
    if _eof < 0:
        return "no %%EOF trailer in the PDF body"
    _before = _after[:_eof] if size <= limit else _after
    if size > limit and not _before.strip():
        _before = tail[:_eof]
    if not _before.strip():
        return "no PDF body between the %PDF- header and the %%EOF trailer"
    # A ONE-BYTE body (`%PDF-1.4\nx\n%%EOF\n`) carries both markers and no
    # content at all, yet satisfied the visual gate. Require either a PDF
    # object or more than one body byte: several backend stubs emit a
    # marker-free textual body, and object streams may compress the page tree.
    # A literal `find` (not `\d+\s+\d+\s+obj`): on a multi-megabyte run of
    # digits the backtracking pattern took quadratic-to-cubic time and hung
    # every render check (a 5 MiB numeric body stalled here for 1800s).
    if b" obj" not in data and len(_before.strip()) < 2:
        return "no PDF object in the body"
    return ""


def pdf_signature_problem(path: Path) -> str:
    """'' when `path` looks like a complete PDF, else the reason it does not.

    A non-empty output file is not a render. `docx2pdf.sh` has always checked
    the `%PDF-` header and the `%%EOF` trailer; the in-process renderer and the
    persistent-PDF cache did not, so a converter that wrote one garbage byte
    and exited 0 was recorded `ok`, and a later run reused the same bytes from
    the cache (PR151-164). The trailer must be near the END, not merely
    somewhere in the bytes: a truncated file whose text stream contains the
    marker must not pass (the 2026-10-28 audit's F64 made the same distinction
    for the shell converter).
    """
    try:
        size = path.stat().st_size
        if size <= 0:
            return "the file is empty"
        with path.open("rb") as fh:
            head = fh.read(1024)
            if not head.startswith(b"%PDF-"):
                # The header is the FILE MAGIC at offset zero. `in the first
                # 1024 bytes` accepted a text file with the marker somewhere
                # near the top as a "PDF" (F-074).
                return "no %PDF- header at the start of the file"
            tail_len = min(2048, size)
            fh.seek(-tail_len, os.SEEK_END)
            if b"%%EOF" not in fh.read(tail_len):
                return ("no %%EOF trailer in the last 2048 bytes "
                        "(the file is truncated or not a PDF)")
    except OSError as e:
        return f"{type(e).__name__}: {e}"
    return ""


def render_docx_visual(docx: Path, out_dir: Path, renderer=None,
                       timeout: float = 900, page_images: bool = True) -> dict:
    """Render ONE DOCX to PDF + page PNGs under `out_dir`.

    `renderer` pins ONE renderer (tests, retries); None tries the whole choice
    list in order -- the docx-converter MCP tool first, then docx2pdf.sh, then
    LibreOffice -- because pagination, fonts and headers/footers differ between
    Word and LibreOffice. The renderer that actually produced the PDF, and any
    lower-fidelity fallbacks, are recorded so the agents and the decision report
    can state them.

    `page_images=False` skips the page-PNG pass (the persistent PDF store of
    `run_pdf_conversion()` needs the PDF only; the agents' visual passes keep
    the default).
    """
    if renderer is None:
        choices = visual_renderer_choices()
        if not choices:
            return {"ok": False, "renderer": "none",
                    "error": "no DOCX->PDF renderer is installed (docx-converter MCP tool, "
                             "docx2pdf.sh or LibreOffice)"}
        failures = []
        for cand in choices:
            # The fallback loop must carry the caller's policy: dropping them
            # here silently restored the 900 s default and re-enabled the page
            # PNGs that `page_images=False` exists to skip.
            res = render_docx_visual(docx, out_dir, cand, timeout=timeout,
                                     page_images=page_images)
            if res.get("ok"):
                if failures:
                    res["fallbacks"] = failures
                return res
            failures.append({"renderer": cand[0], "error": res.get("error")})
        return {"ok": False, "renderer": choices[0][0], "attempts": failures,
                "error": "no renderer produced a PDF: "
                         + "; ".join(f"{f['renderer']}: {f['error']}" for f in failures)[:300]}
    name, exe = renderer
    # `out_dir` is the CONTAINMENT boundary of this render: a link (or a
    # non-directory) at that path used to be followed by mkdir/mkdtemp/
    # shutil.move, writing outside the requested directory while returning
    # ok=True (F17). A symlinked ancestor may be the operator's legitimate root
    # spelling, but the final component must be a real directory.
    if out_dir.is_symlink():
        return {"ok": False, "renderer": name,
                "error": f"refusing to render into a symlinked output directory: {out_dir}"}
    try:
        # The final-component check above cannot see a link higher up: with an
        # absent final component `is_symlink()` is False, and a symlinked
        # ancestor redirected mkdir(parents=True)/mkdtemp/shutil.move outside
        # while this function returned ok=True (F17). Walk every existing
        # component; the walk stops at the registered run root, so a legitimate
        # symlinked root spelling above that anchor stays accepted (F128/F07).
        _refuse_symlinked_parent(out_dir / "_")
    except OSError as e:
        return {"ok": False, "renderer": name,
                "error": f"refusing to render through a symlinked output path: {e}"}
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # A regular file at the cache/output path raised FileExistsError out of
        # the render chain instead of the documented failure result (F19).
        return {"ok": False, "renderer": name,
                "error": (f"cannot create the output directory {out_dir} "
                          f"({type(e).__name__}: {e})")}
    if name == "none" or exe is None:
        return {"ok": False, "renderer": "none", "error": "no DOCX->PDF renderer on PATH"}
    try:
        tmp = Path(tempfile.mkdtemp(prefix="vrender_", dir=str(out_dir)))
    except OSError as e:
        # A full/read-only output directory must return the documented failure
        # result instead of raising OSError out of render_docx_visual (F62).
        return {"ok": False, "renderer": name,
                "error": (f"cannot create a temporary render directory in {out_dir} "
                          f"({type(e).__name__}: {e})")}
    try:
        src = tmp / docx.name
        shutil.copy2(docx, src)
        proc = None
        if name.startswith("mcp:"):
            conv = mcp_convert_docx_to_pdf(exe, src, timeout=timeout)
            if not conv.get("ok"):
                return {"ok": False, "renderer": name, "error": conv.get("error")}
            pdf = Path(conv["pdf"])
        elif name == "word":
            # The script bounds its own call, but only the CALLER can kill the
            # Windows Word/COM server it started (a WSL process-group kill does
            # not reach it).  Hand it a pid file and clean up after a timeout,
            # so a hung Word cannot poison the next render.
            pid_file = tmp / "windows-pids"
            word_env = dict(os.environ, DOCX_MCP_WINDOWS_PID_FILE=str(pid_file))
            try:
                proc = _run_render_subprocess([str(exe), str(src)], timeout=timeout,
                                              cwd=str(tmp), env=word_env)
            except subprocess.TimeoutExpired:
                _kill_recorded_windows_pids(pid_file)
                raise
            except ToolOutputOverBudget as exc:
                _kill_recorded_windows_pids(pid_file)
                return {"ok": False, "renderer": name, "error": str(exc)}
            if proc.returncode in (124, 137):
                # docx2pdf.sh's own bound fired (124) or its SIGKILL grace did.
                _kill_recorded_windows_pids(pid_file)
            pdf = src.with_suffix(".pdf")
        else:
            profile = tmp / "lo_profile"
            try:
                proc = _run_render_subprocess(
                    [str(exe), "--headless",
                     f"-env:UserInstallation=file://{profile}",
                     "--convert-to", "pdf", "--outdir", str(tmp), str(src)],
                    timeout=timeout)
            except ToolOutputOverBudget as exc:
                return {"ok": False, "renderer": name, "error": str(exc)}
            pdf = tmp / (src.stem + ".pdf")
        if not pdf.is_file() or pdf.stat().st_size == 0:
            detail = (_child_output(getattr(proc, "stderr", None))
                      + _child_output(getattr(proc, "stdout", None))) \
                .strip().replace("\n", " ")[:200]
            return {"ok": False, "renderer": name,
                    "error": f"the renderer produced no PDF: {detail}"}
        # A non-empty file is not a render. Validate the signature BEFORE
        # moving it into place (and before the page-image pass), so a broken
        # converter cannot be recorded `ok` and cached for the next run.
        _sig = pdf_signature_problem(pdf)
        if _sig:
            detail = (_child_output(getattr(proc, "stderr", None))
                      + _child_output(getattr(proc, "stdout", None))) \
                .strip().replace("\n", " ")[:200]
            return {"ok": False, "renderer": name,
                    "error": f"the renderer produced a non-PDF file ({_sig})"
                             + (f": {detail}" if detail else "")}
        # A 15-byte `%PDF-1.4\n%%EOF\n` passes the two SIGNATURE markers but
        # renders nothing: it was recorded as `ok: True, pages: 0`, so a
        # converter that wrote a header and a trailer satisfied the render gate
        # (F31). A real render always writes content between them. The check is
        # applied to the renderer's OUTPUT only; `pdf_signature_problem` keeps
        # its documented signature contract for evidence/cache readers.
        _body = _render_output_body_problem(pdf)
        if _body:
            detail = (_child_output(getattr(proc, "stderr", None))
                      + _child_output(getattr(proc, "stdout", None))) \
                .strip().replace("\n", " ")[:200]
            return {"ok": False, "renderer": name,
                    "error": f"the renderer produced a non-render ({_body})"
                             + (f": {detail}" if detail else "")}
        final_pdf = out_dir / (docx.stem + ".pdf")
        # Mirror docx2pdf.sh's destination guard: `shutil.move` FOLLOWS a
        # symlink to a directory and moves the bytes INSIDE it, returning
        # success while no regular PDF exists at the documented path (F18).
        if final_pdf.is_symlink() or (final_pdf.exists()
                                      and not final_pdf.is_file()):
            return {"ok": False, "renderer": name,
                    "error": ("refusing to replace a symlinked/non-regular "
                              f"destination: {final_pdf}")}
        # Check the page count BEFORE installing the bytes: a renderer that
        # produced a 0-page PDF used to overwrite the previous valid render at
        # final_pdf and only THEN return ok=False, so a later fallback failure
        # left the failed attempt in place of the last good PDF.
        pages = _pdf_page_count(pdf)
        page_count_known = pages is not None
        if page_count_known and pages == 0:
            return {"ok": False, "renderer": name,
                    "error": "the renderer produced a PDF with 0 pages (no rendered content)"}
        shutil.move(str(pdf), str(final_pdf))
        pngs = []
        warnings = []
        if page_images and shutil.which("pdftoppm"):
            prefix = out_dir / docx.stem
            try:
                proc = subprocess.run(["pdftoppm", "-r", str(VISUAL_PAGE_DPI),
                                       "-png", str(final_pdf), str(prefix)],
                                      capture_output=True, timeout=600)
                if proc.returncode != 0:
                    # A failed page-image pass used to return ok with no
                    # warning at all (F70).
                    _err = _child_output(getattr(proc, "stderr", None)).strip()[:160]
                    warnings.append(f"pdftoppm exited {proc.returncode}"
                                    + (f": {_err}" if _err else ""))
            except (OSError, subprocess.SubprocessError) as e:      # noqa: BLE001
                # The PDF has already been moved into place: a page-image
                # timeout must not turn a successful render into a failure and
                # send the chain to a lower-fidelity renderer.
                warnings.append(f"page images not produced ({type(e).__name__}: {e})")
            # Page numbers sort numerically (page-10 after page-2), and the
            # stem is matched literally: a stem like `Papers[1]` made the old
            # glob a character class and returned zero pages.
            pngs = _page_png_names(out_dir, docx.stem)
            if not pngs:
                warnings.append("pdftoppm produced no page images")
            # Only fall back to the image count when pdfinfo could NOT report a
            # page count. `(pages or 0) or len(pngs)` ran before the zero-page
            # guard, so a stale `paper-1.png` in out_dir turned a known 0-page
            # PDF into `ok: True, pages: 1` when pdftoppm failed (F09).
            if pages is None:
                pages = len(pngs)
        result = {"ok": True, "renderer": name, "pdf": final_pdf.name,
                  "pages": pages or 0, "pngs": pngs}
        if warnings:
            result["warnings"] = warnings
        return result
    except (OSError, subprocess.SubprocessError) as e:                  # noqa: BLE001
        return {"ok": False, "renderer": name, "error": f"{type(e).__name__}: {e}"}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


