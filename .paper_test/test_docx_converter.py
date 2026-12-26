#!/usr/bin/env python3
"""The `docx2pdf.sh` CLI must be tried FIRST for any .docx -> .pdf.

Run:  python3 .paper_test/test_docx_converter.py

Asserts:
  * the Codex config parser recognises `[mcp_servers.docx-converter]` (plain and
    quoted section names, CODEX_HOME aware) and refuses a section whose server
    script is missing;
  * the probe list puts `docx2pdf.sh` first, the MCP tool second, and reports
    them in the "converters available" summary in that order;
  * every prompt (review, rewrite, revise, integration, judge) instructs the
    agent to run `docx2pdf.sh` BEFORE the `docx-converter` MCP tool
    (`convert_docx_to_pdf`) and before any other converter, in the right order,
    and to render into a writable work directory instead of the hash-verified
    read-only views;
  * optionally (`PAPER_TEST_DOCX_MCP=1`), a real stdio handshake with the server
    (tools/list) and a real conversion of a scratch .docx.

`PAPER_WS` retargets the suite at another copy of the tree.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_mcp", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_mcp"] = nb
spec.loader.exec_module(nb)

FAILS = []
TMPDIRS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def skip(name, why):
    print(f"[skip] {name}  -- {why}")


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# =====================================================================
# The probe: is the MCP server configured (and startable)?
# =====================================================================

def test_config_probe():
    print("== the Codex config probe ==")
    tmp = scratch("paper_mcp_cfg_")
    script = tmp / "server" / "index.js"
    script.parent.mkdir(parents=True)
    script.write_text("// fake mcp server\n", encoding="utf-8")
    # The probe asks whether the server is CONFIGURED **and startable**: it
    # requires the shell script the tool drives beside the server (or on PATH,
    # or via DOCX2PDF_SH). Without this companion the fixture passes or fails
    # depending on the MACHINE (a clean checkout has no docx2pdf.sh on PATH) --
    # put a stub beside the fake server so the check is hermetic.
    companion = script.parent / "docx2pdf.sh"
    companion.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    companion.chmod(0o755)
    node = tmp / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    cfg = tmp / "config.toml"
    cfg.write_text(
        'model = "x"\n'
        "\n"
        "[mcp_servers.deepseek-vision]\n"
        'command = "npx"\n'
        "\n"
        "[mcp_servers.docx-converter]\n"
        f'command = "{node}"\n'
        f'args = ["{script}"]\n'
        "startup_timeout_sec = 20\n",
        encoding="utf-8")
    real_path = nb.codex_config_path
    nb.codex_config_path = lambda: cfg
    try:
        check("a configured server with an existing script is detected",
              nb.mcp_server_configured("docx-converter") is True)
        check("an unrelated/absent server name is not detected",
              nb.mcp_server_configured("some-other-server") is False)
        check("probe_available() routes mcp: specs to the config probe",
              nb.probe_available("mcp:docx-converter") is True
              and nb.probe_available("mcp:missing-server") is False)
        # a deleted server script must not look configured
        script.unlink()
        check("a section whose server script was deleted is NOT usable",
              nb.mcp_server_configured("docx-converter") is False)
        script.write_text("// back\n", encoding="utf-8")
        # quoted section name (codex writes it when the name needs quoting)
        cfg.write_text('[mcp_servers."docx-converter"]\n'
                       f'command = "{node}"\nargs = ["{script}"]\n', encoding="utf-8")
        check("a quoted [mcp_servers.\"name\"] section is detected",
              nb.mcp_server_configured("docx-converter") is True)
        # no config at all
        nb.codex_config_path = lambda: tmp / "nope.toml"
        check("a missing config file yields False", nb.mcp_server_configured("docx-converter") is False)
    finally:
        nb.codex_config_path = real_path
        nb._VISUAL_TOOLS_CACHE = None
    # CODEX_HOME is honoured
    cfg_home = tmp / "codex_home"
    cfg_home.mkdir()
    (cfg_home / "config.toml").write_text('[mcp_servers.docx-converter]\n'
                                          f'command = "{node}"\nargs = ["{script}"]\n',
                                          encoding="utf-8")
    old_home = os.environ.get("CODEX_HOME")
    os.environ["CODEX_HOME"] = str(cfg_home)
    try:
        check("CODEX_HOME redirects the config path",
              nb.codex_config_path() == cfg_home / "config.toml"
              and nb.mcp_server_configured("docx-converter") is True)
    finally:
        if old_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = old_home
        nb._VISUAL_TOOLS_CACHE = None


def test_probe_order_and_summary():
    print()
    print("== the probe list and the detected-converter summary ==")
    first_label, first_spec = nb.VISUAL_TOOL_PROBES[0]
    check("docx2pdf.sh is the FIRST probe",
          first_spec == "docx2pdf.sh" and first_label == "docx2pdf.sh",
          f"{first_label} / {first_spec}")
    check("the docx-converter MCP tool is the first FALLBACK (second probe)",
          nb.VISUAL_TOOL_PROBES[1] ==
          (f"docx-converter MCP tool (`{nb.DOCX_MCP_TOOL}`)", f"mcp:{nb.DOCX_MCP_SERVER}"),
          str(nb.VISUAL_TOOL_PROBES[1]))
    order = [spec for _label, spec in nb.VISUAL_TOOL_PROBES]
    check("the remaining converters keep their layout-fidelity order",
          order.index("docx2pdf.sh") < order.index("docx") < order.index("soffice")
          < order.index("pandoc"), str(order))
    nb._VISUAL_TOOLS_CACHE = None
    summary = nb.visual_tools_summary()
    configured = nb.mcp_server_configured(nb.DOCX_MCP_SERVER)
    check("the summary lists the MCP tool iff the server is configured",
          ("docx-converter" in summary) == configured, summary)
    if configured and "docx2pdf.sh" in summary:
        check("the summary lists docx2pdf.sh before the MCP tool",
              summary.find("docx2pdf.sh") < summary.find("docx-converter"), summary)
    elif "docx2pdf.sh" in summary:
        skip("docx2pdf.sh is listed before the MCP tool",
             "the docx-converter MCP tool is not configured")
    else:
        skip("docx2pdf.sh is listed before the MCP tool", "docx2pdf.sh is not on PATH")
    # a cache rebuild after a config change reflects the new state
    real_path = nb.codex_config_path
    tmp = scratch("paper_mcp_cache_")
    nb.codex_config_path = lambda: tmp / "missing.toml"
    nb._VISUAL_TOOLS_CACHE = None
    try:
        check("an unconfigured machine omits the MCP tool from the summary",
              "docx-converter" not in nb.visual_tools_summary())
    finally:
        nb.codex_config_path = real_path
        nb._VISUAL_TOOLS_CACHE = None


# =====================================================================
# The prompts: run docx2pdf.sh before the MCP tool and any other converter
# =====================================================================

def test_prompts_prefer_the_cli():
    print()
    print("== every prompt tries docx2pdf.sh first (and renders safely) ==")
    sb = Path("/tmp/paper_mcp_sb")
    prompts = {
        "review": nb.review_prompt(sb, "r1_guided_review", 1),
        "rewrite": nb.rewrite_prompt(sb, "r1_wstruct1", 1),
        "revise": nb.revise_prompt(sb, "r1_a2_revise", 1),
        "integrate": nb.integrate_prompt(sb, "r1_i1", 1, "a1", ["wstruct1"]),
        "judge": nb.judge_prompt(sb, "r1_judge_t1_j1", 1, "t1", 1, 3, ["v1"]),
    }
    for name, text in prompts.items():
        flat = " ".join(text.split())
        unresolved = sorted(set(re.findall(r"@@[A-Z0-9_]+@@", text)))
        check(f"{name}: the prompt names the CLI and demands it FIRST",
              "ALWAYS TRY THE `docx2pdf.sh` CLI FIRST" in flat
              and "BEFORE ANY OTHER CONVERTER" in flat,
              f"unresolved={unresolved}")
        check(f"{name}: the MCP tool is named as a converter fallback",
              f"`{nb.DOCX_MCP_TOOL}`" in text
              and "the `docx-converter` MCP tool" in flat)
        check(f"{name}: the prompt warns that a read-only view must stay byte-identical",
              "NEVER INTO A READ-ONLY INPUT" in flat
              and "hash-verified" in flat and "work/" in flat)
        check(f"{name}: the prompt has no unresolved tokens", not unresolved, str(unresolved))
        check(f"{name}: the optional docx CLI block repeats the CLI-first rule",
              "`docx2pdf.sh` comes FIRST" in flat)
        check(f"{name}: the detected-converter line names the MCP tool when configured",
              ("docx-converter MCP tool" in flat) == nb.mcp_server_configured(nb.DOCX_MCP_SERVER),
              flat[flat.find("Converters available"):][:120])
    # the authoritative converter order, taken from the visual rule itself
    visual = " ".join(nb.visual_inspection_block("X").split())
    idx = [visual.find("docx2pdf.sh FILE"), visual.find("the `docx-converter` MCP tool"),
           visual.find("docx render FILE --out pages/"), visual.find("soffice --headless")]
    check("the visual rule orders the converters docx2pdf -> MCP -> docx render -> LibreOffice",
          all(i >= 0 for i in idx) and idx == sorted(idx), str(idx))
    check("the visual rule tells the agent the CLI is the FIRST choice",
          "ALWAYS TRY THE `docx2pdf.sh` CLI FIRST" in visual)


# =====================================================================
# Optional live handshake / conversion
# =====================================================================

def mcp_server_argv(cfg: Path, name: str):
    """The argv the Codex config would use to start server `name` (or None).

    The config's `command` matters: several node versions may be on PATH, and
    only the one the operator configured is guaranteed to have the server's
    dependencies. Parsing it here keeps the test faithful to what an agent
    session actually starts.
    """
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    header = re.compile(r"^\s*\[\s*mcp_servers\s*\.\s*(?:\"" + re.escape(name) + r"\"|'" +
                        re.escape(name) + r"'|" + re.escape(name) + r")\s*\]\s*$", re.MULTILINE)
    m = header.search(text)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^\s*\[", rest, re.MULTILINE)
    body = rest[:nxt.start()] if nxt else rest
    cmd = re.search(r'^\s*command\s*=\s*"([^"]+)"', body, re.MULTILINE)
    args = re.search(r"^\s*args\s*=\s*(\[[^\]]*\])", body, re.MULTILINE)
    if not cmd:
        return None
    argv = [cmd.group(1)]
    if args:
        try:
            argv += [str(a) for a in json.loads(args.group(1))]
        except ValueError:
            return None
    return argv


def mcp_roundtrip(argv, docx: Path = None, timeout: float = 120.0):
    """Speak the MCP stdio protocol: initialize, tools/list, optionally call."""
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    errors = []

    def send(msg):
        try:
            proc.stdin.write(json.dumps(msg) + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            errors.append(f"{type(e).__name__}: {e}")

    def read_one(limit: float):
        box = {}

        def rd():
            box["line"] = proc.stdout.readline()
        t = threading.Thread(target=rd, daemon=True)
        t.start()
        t.join(limit)
        return box.get("line", "")

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "clientInfo": {"name": "paper-test", "version": "0"}}})
        init = read_one(20)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tools = read_one(20)
        call = ""
        if docx is not None:
            send({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": nb.DOCX_MCP_TOOL, "arguments": {"docxPath": str(docx)}}})
            call = read_one(timeout)
        return init, tools, call
    except (BrokenPipeError, OSError) as e:
        return "", "", f"transport error: {e}"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:                                        # noqa: BLE001
            proc.kill()


# =====================================================================
# `codex exec` cannot call an MCP tool it is not allowed to approve
# =====================================================================
# Approval policy `never` (what `codex exec` runs with) DENIES an MCP tool call
# that wants approval instead of queueing it for the operator, so the runner has
# to hand the session a per-server `-c` override or the tool is unreachable and
# every prompt falls through to docx2pdf.sh.

def test_codex_exec_mcp_approval():
    print()
    print("== codex exec: the MCP approval override ==")
    tmp = scratch("paper_mcp_approval_")
    script = tmp / "server" / "index.js"
    script.parent.mkdir(parents=True)
    script.write_text("// fake mcp server\n", encoding="utf-8")
    # Hermetic companion, exactly as in `test_config_probe`: "configured" also
    # means "the docx2pdf.sh its tool drives is reachable", so the fixture must
    # provide it instead of relying on the machine's PATH.
    companion = script.parent / "docx2pdf.sh"
    companion.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    companion.chmod(0o755)
    cfg = tmp / "config.toml"
    cfg.write_text("[mcp_servers.docx-converter]\n"
                   f'command = "node"\nargs = ["{script}"]\n',
                   encoding="utf-8")
    real_path = nb.codex_config_path
    want = f'mcp_servers.{nb.DOCX_MCP_SERVER}.default_tools_approval_mode="approve"'
    nb.codex_config_path = lambda: cfg
    try:
        argv = nb.agent_argv("codex")
        check("the configured converter is pre-approved in the codex argv",
              argv == ["codex", "exec", "-c", want, "-"], " ".join(argv))
        check("the prompt positional `-` stays last",
              argv[-1] == "-", " ".join(argv))
        check("resolve_agent_cmd() returns the same, override included",
              want in nb.resolve_agent_cmd("codex", None, use_env=False))
        check("no approval/sandbox bypass flag is used",
              not [a for a in argv if a in ("--approve-for-me", "--full-auto", "-a",
                                            "--ask-for-approval", "-s", "--sandbox",
                                            "--dangerously-bypass-approvals-and-sandbox",
                                            "--dangerously-bypass-hook-trust")],
              " ".join(argv))
        # Exactly the two documented one-tool document services are approved --
        # the renderer and the Word-native compare engine -- and nothing else.
        check("only the two documented document services are approved",
              [spec[0] for spec in nb.MCP_APPROVALS]
              == [nb.DOCX_MCP_SERVER, nb.DOCX_COMPARE_MCP_SERVER]
              and all(spec[1] == "default_tools_approval_mode" and spec[2] == "approve"
                      for spec in nb.MCP_APPROVALS),
              str(nb.MCP_APPROVALS))
        # an operator-supplied argv is authoritative and must not be rewritten
        explicit = '["codex","exec","-"]'
        check("--agent-cmd is passed through untouched",
              nb.resolve_agent_cmd("codex", explicit) == ["codex", "exec", "-"],
              nb.resolve_agent_cmd("codex", explicit))
    finally:
        nb.codex_config_path = real_path
    # a machine without the server must not get a half-configured override
    nb.codex_config_path = lambda: tmp / "missing.toml"
    try:
        check("no override when the server is not configured",
              nb.agent_argv("codex") == ["codex", "exec", "-"]
              and nb.configured_mcp_approvals() == [],
              " ".join(nb.agent_argv("codex")))
    finally:
        nb.codex_config_path = real_path
    check("the claude preset is left alone",
          nb.agent_argv("claude") == nb.AGENT_PRESETS["claude"])


# =====================================================================
# Converter safety: macros stay disabled, and the server cap honours the caller
# =====================================================================

def test_converter_safety_and_timeout_parity():
    """docx2pdf.sh must not run macros; no cap may undercut the caller.

    Word's automation default is msoAutomationSecurityLow, i.e. macros in the
    opened document are ENABLED: converting an untrusted submission would run
    its payload on the operator's host. And the server's own 180 s kill made a
    slow-but-valid Word render fail before the orchestrator's 900 s budget, so
    the first-choice renderer silently degraded to a lower-fidelity fallback.
    The same rule binds the scripts' OWN caps (C10, one layer down): a
    `DOCX2PDF_TIMEOUT`/`DOCXCOMPARE_TIMEOUT` default below that budget fails a
    slow-but-valid conversion before the caller's timeout, and a SIGTERM-only
    timeout cannot bound a child that ignores it.
    """
    print()
    print("== converter safety: no macro execution, no truncated render budget ==")
    sh = (WS / "docx2pdf.sh").read_text(encoding="utf-8")
    disable = sh.find(r"\$word.AutomationSecurity = 3")
    open_doc = sh.find(r"\$word.Documents.Open(")
    check("docx2pdf.sh forces msoAutomationSecurityForceDisable before Documents.Open",
          disable >= 0 and open_doc >= 0 and disable < open_doc,
          f"AutomationSecurity@{disable} Documents.Open@{open_doc}")
    index = WS / "mcp-docx-converter" / "index.js"
    src = index.read_text(encoding="utf-8")
    m = re.search(r"timeout:\s*(\d[\d_]*)\s*,\s*maxBuffer", src)
    check("the MCP conversion call declares an explicit timeout", bool(m),
          m.group(0) if m else "no `timeout: N, maxBuffer` in index.js")
    budget_s = inspect.signature(nb.render_docx_visual).parameters["timeout"].default
    if m:
        cap_ms = int(m.group(1).replace("_", ""))
        # F043: the server timer must fire BEFORE the caller's deadline so the
        # server can run its own tree kill/diagnostics; a cap at or above the
        # render budget let the client kill it first.
        check("the MCP server cap is below the orchestrator's render budget",
              cap_ms < int(budget_s) * 1000,
              f"server {cap_ms} ms vs render_docx_visual {budget_s} s")
    # The shell scripts bound their own Word call. The bound must sit at or
    # above the caller's budget (the converter and the redline chain both cap
    # the call at render_docx_visual's default), and `-k` must escalate, or a
    # TERM-ignoring powershell.exe keeps the wrapper waiting forever.
    for name, variable in (("docx2pdf.sh", "DOCX2PDF_TIMEOUT"),
                           ("docxcompare.sh", "DOCXCOMPARE_TIMEOUT")):
        body = (WS / name).read_text(encoding="utf-8")
        cap = re.search(r"\$\{" + variable + r":-(\d+)\}", body)
        check(f"{name}'s own {variable} default is not below the render budget",
              bool(cap) and int(cap.group(1)) >= int(budget_s),
              f"{variable} {cap.group(1) if cap else 'missing'} vs {budget_s} s")
        kill = re.search(r'"\$TIMEOUT_BIN"\s+-k\s+\d+', body)
        check(f"{name} escalates to SIGKILL so a TERM-ignoring child cannot hang it",
              bool(kill),
              kill.group(0) if kill else "no `timeout -k <grace> <cap>` in the script")


def test_refusal_messages_evaluate():
    """The server's refusal paths must EVALUATE, not throw a tagged-template TypeError.

    Two adjacent template literals with no `+` between them parse as a function
    call on a string, so the refusal itself raises before it can be returned.
    The real server needs the MCP SDK (not shipped), so the expressions are
    extracted from index.js and evaluated with Node directly.
    """
    node = shutil.which("node")
    if not node:
        skip("MCP refusal messages evaluate", "node is not installed")
        return
    src = (WS / "mcp-docx-converter" / "index.js").read_text(encoding="utf-8")
    refusals = []
    for m in re.finditer(r"text:\s*", src):
        rest = src[m.end():]
        if not rest.lstrip().startswith("`refused"):
            continue
        end = rest.find("}]")
        if end != -1:
            refusals.append(rest[:end].rstrip().rstrip("}").strip())
    ok, detail = bool(refusals), ""
    for expr in refusals:
        # `containedSpawnPath()` failures are refused with the caught error's
        # message, so the evaluation scope defines the `error` a catch block
        # would bind; the check is still about the template evaluating at all
        # (an adjacent-template TypeError throws before the server can refuse).
        js = ("const docxPath='/tmp/x.docx'; const abs='/tmp/x.docx'; "
              "const realInput='/tmp/x.docx'; "
              "const spawnPath='/tmp/x.docx'; const finalPdf='/tmp/x.pdf'; "
              "const error={message:'outside DOCX_MCP_ALLOWED_ROOTS'}; try { console.log(String("
              + expr + ")); } catch (e) { console.log('THROWS '+e.message); process.exit(3); }")
        proc = subprocess.run([node, "-e", js], capture_output=True, text=True)
        if proc.returncode != 0:
            ok = False
            detail = f"{expr[:50]} -> {(proc.stdout + proc.stderr).strip()[:160]}"
            break
    check("MCP refusal messages evaluate (no adjacent-template TypeError)",
          ok, detail or f"{len(refusals)} refusal message(s) evaluated")


def test_live_server_if_available():
    print()
    print("== the live docx-converter server (handshake; conversion opt-in) ==")
    cfg = nb.codex_config_path()
    argv = mcp_server_argv(cfg, nb.DOCX_MCP_SERVER)
    if not argv:
        skip("live MCP handshake", f"no [{nb.DOCX_MCP_SERVER}] entry in {cfg}")
        return
    missing = [a for a in argv if a.startswith("/") and not Path(a).exists()]
    if missing:
        skip("live MCP handshake", f"configured path(s) missing: {missing}")
        return
    init, tools, _call = mcp_roundtrip(argv)
    if not init and not tools:
        skip("live MCP handshake", "the configured server did not answer (see stderr)")
        return
    check("the server answers initialize with its name",
          "docx-converter" in init, init[:120])
    check("tools/list offers convert_docx_to_pdf",
          nb.DOCX_MCP_TOOL in tools, tools[:200])
    if os.environ.get("PAPER_TEST_DOCX_MCP") != "1":
        skip("live docx->pdf conversion",
             "set PAPER_TEST_DOCX_MCP=1 to run it (needs Microsoft Word / WSL interop)")
        return
    tmp = scratch("paper_mcp_conv_")
    docx_cli = shutil.which("docx")
    if docx_cli is None:
        skip("live docx->pdf conversion", "the `docx` CLI is not available to build a sample")
        return
    md = tmp / "sample.md"
    md.write_text("# Sample\n\nHello from the MCP test.\n", encoding="utf-8")
    sample = tmp / "sample-a.docx"
    subprocess.run([docx_cli, "create", str(sample), "--from", str(md), "--force"],
                   capture_output=True, text=True, timeout=120)
    if not sample.is_file():
        skip("live docx->pdf conversion", "could not build the sample .docx")
        return
    _init, _tools, call = mcp_roundtrip(argv, docx=sample, timeout=240)
    pdf = sample.with_suffix(".pdf")
    check("the MCP tool reports success",
          '"result"' in call and '"isError":true' not in call, call[:200])
    check("the MCP tool wrote the PDF next to the .docx",
          pdf.is_file() and pdf.stat().st_size > 1000,
          f"{pdf} {pdf.stat().st_size if pdf.is_file() else '-'} bytes")


# =====================================================================
# The stdio client: the server's (UTF-8) answer must decode under any locale
# =====================================================================
# docx2pdf.sh's server answers in Chinese ("转换成功！..."), i.e. multibyte UTF-8
# beyond ASCII. `Popen(text=True)` without an explicit encoding decodes the
# child's stdout with the PARENT's preferred encoding, so a non-UTF-8 locale
# (LC_ALL=C) kills the reader thread and a correct answer is reported as "did
# not answer"; the agent-execution Popen in the same module already pins
# encoding="utf-8". This drives the REAL client against a stub server in a child
# process whose default encoding is not UTF-8.
FAKE_MCP_SERVER = r'''
import json, sys
# The real server is Node: its stdio is UTF-8 whatever the locale says.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except ValueError:
        continue
    if msg.get("id") is None:
        continue
    if msg.get("method") == "initialize":
        out = {"jsonrpc": "2.0", "id": msg["id"],
               "result": {"protocolVersion": "2025-06-18", "capabilities": {},
                          "serverInfo": {"name": "stub", "version": "1"}}}
    else:
        out = {"jsonrpc": "2.0", "id": msg["id"],
               "result": {"content": [{"type": "text", "text": "转换成功！输出信息:\nok"}]}}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()
'''

MCP_CLIENT_CHILD = r'''
import importlib.util, json, locale, sys
from pathlib import Path
ws, server, report = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
out = {"encoding": locale.getpreferredencoding(False)}
spec = importlib.util.spec_from_file_location("nb_child", str(ws / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["nb_child"] = nb
spec.loader.exec_module(nb)
rep = nb.mcp_stdio_tool_call({"command": sys.executable, "args": [str(server)]},
                             "convert_docx_to_pdf", {"docxPath": "/tmp/x.docx"}, timeout=20)
text = "".join(str(c.get("text") or "") for c in (rep.get("result") or {}).get("content") or []
               if isinstance(c, dict))
out.update({"ok": bool(rep.get("ok")), "error": rep.get("error"), "chars": len(text),
            "kept": "转换成功" in text})
report.write_text(json.dumps(out, ensure_ascii=True), encoding="utf-8")
'''


def test_mcp_client_decodes_utf8_answer():
    print("== the stdio client decodes the server's UTF-8 answer under a C locale ==")
    tmp = scratch("paper_mcp_locale_")
    # Both scripts go through FILES: the C-locale child cannot even decode a
    # non-ASCII `-c` argument, and Python source is UTF-8 by default.
    server, child, report = tmp / "stub_server.py", tmp / "client_child.py", tmp / "report.json"
    server.write_text(FAKE_MCP_SERVER, encoding="utf-8")
    child.write_text(MCP_CLIENT_CHILD, encoding="utf-8")
    env = dict(os.environ, LC_ALL="C", LANG="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0")
    res = subprocess.run([sys.executable, str(child), str(WS), str(server), str(report)],
                         env=env, capture_output=True, text=True, timeout=120)
    if res.returncode != 0 or not report.is_file():
        check("the C-locale client child ran", False,
              (res.stderr or res.stdout or "")[-300:])
        return
    got = json.loads(report.read_text(encoding="utf-8"))
    if str(got.get("encoding") or "").lower().replace("-", "").replace("_", "") in (
            "utf8", "utf8mode", "cp65001"):
        # macOS and UTF-8-mode builds cannot be forced into a non-UTF-8 default
        skip("the client decodes a non-ASCII answer under a C locale",
             f"this box's C locale still decodes as {got.get('encoding')!r}")
        return
    check("a correct (Chinese) server answer is not lost to a decode error",
          got.get("ok") is True and got.get("kept") is True, json.dumps(got))


def main() -> int:
    sections = (("probe", test_config_probe),
                ("probe", test_probe_order_and_summary),
                ("prompts", test_prompts_prefer_the_cli),
                ("safety", test_converter_safety_and_timeout_parity),
                ("refusals", test_refusal_messages_evaluate),
                ("mcp-client", test_mcp_client_decodes_utf8_answer),
                ("codex-exec", test_codex_exec_mcp_approval),
                ("live", test_live_server_if_available))
    try:
        for name, fn in sections:
            try:
                fn()
            except Exception as e:                                  # noqa: BLE001
                check(f"{name} section completed", False, f"{type(e).__name__}: {e}")
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL DOCX-CONVERTER CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
