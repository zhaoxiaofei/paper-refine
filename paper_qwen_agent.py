#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Qwen3.8-27B agent adapter for the paper-refine pipeline.

The pipeline normally launches a coding harness (`codex exec`, `dsh
--profile headless`, ...). This adapter keeps that harness and points it at an
OpenAI-compatible vLLM server:

    ssh -p 52080 -N -L 8000:127.0.0.1:8000 zxf@101.6.31.113
    curl http://127.0.0.1:8000/v1/models
    {"data":[{"id":"qwen3.8-27b", ...}]}

It is selected with `--agent-model qwen38-27b` (or `"agent_model":
"qwen38-27b"` in pipeline_config.json). The harness is chosen with
PAPER_QWEN_HARNESS:

    codex  (default)  `codex exec` with a custom `model_provider=qwen` route
    dsh               `dsh --profile headless` with a generated llm-pi-ai patch
    claude            `claude --print` against vLLM's Anthropic Messages
                      endpoint (when the server serves it)
    chat              a direct /v1/chat/completions call (text-only; no tools)

The SSH tunnel is started only when the endpoint is not already reachable. A
tunnel this process started is stopped on exit; a tunnel the operator already
had is left alone.

Environment (all optional):

    PAPER_QWEN_BASE_URL        default http://127.0.0.1:8000/v1
    PAPER_QWEN_MODEL           default qwen3.8-27b
    PAPER_QWEN_API_KEY         default `dummy` (vLLM usually needs no key)
    PAPER_QWEN_HARNESS         codex | dsh | claude | chat (default codex)
    PAPER_AGENT_REASONING_EFFORT  shared override (off | minimal | low | medium |
                                high | xhigh | max; default from the model
                                catalog, currently medium)
    PAPER_QWEN_TUNNEL          auto | off | require (default auto)
    PAPER_QWEN_SSH_HOST        default zxf@101.6.31.113
    PAPER_QWEN_SSH_PORT        default 52080
    PAPER_QWEN_TUNNEL_LOCAL    default 8000
    PAPER_QWEN_TUNNEL_REMOTE   default 127.0.0.1:8000
    PAPER_QWEN_CONTEXT_WINDOW  default from the shared model catalog (the
                               deployment's window)
    PAPER_QWEN_MAX_TOKENS      default from the shared model catalog (the
                               harness reply cap; reasoning tokens count
                               toward it)
    PAPER_QWEN_CHAT_MAX_TOKENS  default from the shared model catalog (the
                               single-shot cap: reasoning + answer)
    PAPER_QWEN_CHECK_TOOLS     1 = probe tool-call support before the harness

`python3 paper_qwen_agent.py --probe` reports the endpoint, model, tunnel and
tool-call support without running a session. `--chat` reads a prompt from
stdin and prints the model's text (for text-only jobs). `--check-tools` exits
0/1 on whether the server accepts `tool_choice=auto`; the live server may need
`--enable-auto-tool-choice --tool-call-parser <parser>` for agentic sessions.

Design boundary: the adapter does not reimplement the harness. It only writes
the provider configuration the harness already understands, forwards the
session's stdin/stdout, and records a capability gap (no tool calls) rather
than silently producing a text-only answer from a stage that needed tools.
"""
from __future__ import annotations

import argparse
import atexit
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from agent_common import model_runtime as rt
except ImportError:  # a test loader may not put the submodule root on sys.path
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent / "agent-common"))
    from agent_common import model_runtime as rt

from agent_common.agent_cli import build_dsh_argv as _build_dsh_argv
from agent_common.chat import (
    ANSWER_EMPTY,
    ANSWER_REASONING_STARVED,
    classify_answer,
    completion_budget,
    message_text,
)

# A redirect must never re-send the Bearer API key to another host. urllib's
# default redirect handler reuses the original request's headers (Authorization
# included), so a compromised or malicious endpoint could 302 one request to an
# attacker host and capture the key. Refuse every 3xx: the handler returns None,
# urllib raises HTTPError, and `_request` reports it as a transport error.
_NO_REDIRECT_OPENER = urllib.request.build_opener(
    rt._NoRedirectHandler, urllib.request.ProxyHandler({}))

#: One provider response is read into memory; a misbehaving or hostile
#: endpoint must not be able to grow that buffer without bound (F71).
MAX_HTTP_RESPONSE_BYTES = 8 << 20


def _read_capped(stream, limit: int = MAX_HTTP_RESPONSE_BYTES) -> bytes:
    """Read at most ``limit`` bytes, or raise ValueError when the body is larger."""
    chunks = []
    total = 0
    while True:
        chunk = stream.read(min(1 << 16, limit + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
        if total > limit:
            raise ValueError(
                f"the provider response body is larger than {limit} bytes")
    return b"".join(chunks)

# These scripts are also loaded by absolute filename by the test runner.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import paper_dsh_runtime
finally:
    sys.path.pop(0)

_dsh_turn_failed = paper_dsh_runtime.line_turn_end_failed

#: Every default below is a shared model setting: the catalog and the runtime
#: in ``agent-common`` own them, so a revision (reasoning level, context
#: length, caps) happens there and reaches this adapter without an edit here.
DEFAULT_BASE_URL = rt.QWEN_DEFAULT_BASE_URL
DEFAULT_MODEL = rt.QWEN_DEFAULT_MODEL
DEFAULT_API_KEY = rt.QWEN_DEFAULT_API_KEY
DEFAULT_HARNESS = "codex"
DEFAULT_EFFORT = rt.QWEN_DEFAULT_EFFORT
DEFAULT_SSH_HOST = "zxf@101.6.31.113"
DEFAULT_SSH_PORT = "52080"
DEFAULT_LOCAL_PORT = "8000"
DEFAULT_REMOTE = "127.0.0.1:8000"

DEFAULT_CONTEXT_WINDOW = rt.QWEN_CONTEXT_WINDOW
DEFAULT_MAX_TOKENS = rt.QWEN_MAX_TOKENS
DEFAULT_CHAT_MAX_TOKENS = rt.QWEN_CHAT_MAX_TOKENS

_TUNNEL = None          # the ssh process THIS adapter started
_TUNNEL_STDERR = None   # a temporary file holding its stderr
_DSH_HOME_TMP = None    # a temporary DSH_HOME copy for a read-only ~/.dsh
_PATCH_TMP = None       # the generated dsh patch file


def _env(name: str, default: str) -> str:
    val = os.environ.get(name)
    return val if val not in (None, "") else default


def _int_env(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except (TypeError, ValueError):
        return default


def _permanent_transport_error(err) -> bool:
    """True for a transport error a retry cannot fix (redirect, auth, DNS/TLS)."""
    text = str(err or "").lower()
    return any(marker in text for marker in (
        "redirect refused", "certificate verify failed",
        "name or service not known", "nodename nor servname",
        "unknown url type",
        # A locally-determined failure: retrying the same URL/body cannot fix
        # it, and the 10s..3600s ladder cost hours before returning it (F112).
        "invalid endpoint url",
        "response body is larger",
        "unauthorized", "forbidden"))


def _normalize_harness(value: str) -> str:
    """Accept both the public harness names and the adapter spellings."""
    name = str(value).strip().lower().replace("_", "-").replace(" ", "-")
    return {"gpt-codex": "codex", "claude-code": "claude"}.get(name, name)


def _qwen_api_key(args, url_secret: str) -> str:
    """CLI/env key, then a key split out of the URL, then the local default."""
    explicit = getattr(args, "api_key", None)
    if explicit is not None:
        # An explicit empty value (`--api-key ''`) is the documented way to
        # force a keyless local endpoint; `if explicit:` silently fell through
        # to the ambient/default key instead (F026).
        return explicit
    env = _env("PAPER_QWEN_API_KEY", "")
    if env:
        return env
    return url_secret or DEFAULT_API_KEY


def _validate_base_url(url: str) -> str:
    """Reject a malformed endpoint ONCE, as a clean ConfigError.

    `urlsplit` raises ValueError for a bracketed host such as `http://[::1`
    (which `config()` used to accept), and that raw traceback escaped every
    request/probe path including the Dots key preflight (F15/F49). Validating
    here also gives the dsh patch generator a usable URL (F48).
    """
    try:
        parsed = urllib.parse.urlsplit(str(url))
    except ValueError as e:
        raise rt.ConfigError(f"invalid --base-url: {e}")
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise rt.ConfigError(
            f"--base-url must be an http(s) URL with a host: {url!r}")
    return url


def _effort_for(family: str, explicit: str) -> str:
    """The shared effort table as a clean ConfigError (F66)."""
    try:
        return rt.normalize_reasoning_effort(family, explicit)
    except rt.ConfigError as e:
        raise rt.ConfigError(f"invalid reasoning effort: {e}")


def config(args=None) -> dict:
    """Resolve the effective endpoint/harness configuration (args > env)."""
    args = args or argparse.Namespace()
    # A URL may carry a credential in its userinfo/query. The base URL is
    # written into codex's argv, the child environment and --probe output, so
    # split the credential off and pass it through the API-key channel.
    raw_base = (getattr(args, "base_url", None)
                or _env("PAPER_QWEN_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
    base, url_secret = rt.split_endpoint_credentials(raw_base)
    base = base.rstrip("/")
    _validate_base_url(base)
    return {
        "base_url": base,
        "model": getattr(args, "model", None) or _env("PAPER_QWEN_MODEL", DEFAULT_MODEL),
        "api_key": _qwen_api_key(args, url_secret),
        "harness": _normalize_harness(getattr(args, "harness", None)
                                       or _env("PAPER_QWEN_HARNESS", DEFAULT_HARNESS)),
        # An explicit --reasoning-effort/flag wins, then the shared
        # PAPER_AGENT_REASONING_EFFORT override, then the adapter's family
        # variable; the shared table maps a level qwen's wire lacks (high/max
        # -> its highest, xhigh).
        "effort": _effort_for(
            "qwen38-27b",
            getattr(args, "reasoning_effort", None)
            or _env("PAPER_AGENT_REASONING_EFFORT", DEFAULT_EFFORT),
        ),
        "tunnel": (getattr(args, "tunnel", None)
                   or _env("PAPER_QWEN_TUNNEL", "auto")).lower(),
        "ssh_host": getattr(args, "ssh_host", None) or _env("PAPER_QWEN_SSH_HOST",
                                                            DEFAULT_SSH_HOST),
        "ssh_port": str(getattr(args, "ssh_port", None) or _env("PAPER_QWEN_SSH_PORT",
                                                               DEFAULT_SSH_PORT)),
        "local_port": str(getattr(args, "local_port", None)
                          or _env("PAPER_QWEN_TUNNEL_LOCAL", DEFAULT_LOCAL_PORT)),
        "remote": getattr(args, "remote", None) or _env("PAPER_QWEN_TUNNEL_REMOTE",
                                                       DEFAULT_REMOTE),
        "context_window": _int_env(
            "PAPER_QWEN_CONTEXT_WINDOW", DEFAULT_CONTEXT_WINDOW
        ),
        "max_tokens": _int_env("PAPER_QWEN_MAX_TOKENS", DEFAULT_MAX_TOKENS),
        "chat_max_tokens": _int_env(
            "PAPER_QWEN_CHAT_MAX_TOKENS", DEFAULT_CHAT_MAX_TOKENS
        ),
        "check_tools": bool(_int_env("PAPER_QWEN_CHECK_TOOLS", 0)),
        "require_tools": bool(_int_env("PAPER_QWEN_REQUIRE_TOOLS", 0)),
    }


def _selection(cfg: dict):
    """The shared selection for this adapter's model."""
    cached = cfg.get("_selection")
    if cached is not None:
        return cached
    try:
        selection = rt.resolve_agent_selection(harness="dsh", model=cfg["model"])
    except rt.ConfigError:
        # The adapter also serves a custom model id at the same endpoint; the
        # shared registry only names the stock models, so keep the provider
        # family and let ``raw_model`` carry the operator's id.
        selection = rt.resolve_agent_selection(harness="dsh", model="qwen38-27b")
    cfg["_selection"] = selection
    return selection


def _request_url(base: str, suffix: str) -> str:
    """`base` with `suffix` added to its PATH, keeping any query/fragment.

    String-concatenating `base + '/chat/completions'` put the new path inside a
    `?model=...` query value, so the request URL was malformed (F039).
    """
    parsed = urllib.parse.urlsplit(str(base))
    path = parsed.path.rstrip("/") + suffix
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment))


def _request(method: str, url: str, payload: dict = None, api_key: str = "",
             timeout: float = 10.0) -> tuple:
    """(status, parsed-body-or-text, error) for one JSON request."""
    data = None
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    try:
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
    except ValueError as e:
        # A malformed base URL must be a clean adapter error, not a raw
        # urllib ValueError traceback (F050).
        return 0, None, f"invalid endpoint URL: {e}"
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            try:
                raw = _read_capped(resp).decode("utf-8", "replace")
            except ValueError as cap_exc:
                return 0, None, str(cap_exc)
            try:
                return resp.status, json.loads(raw), ""
            except (ValueError, RecursionError):
                return resp.status, raw, ""
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            # `_NoRedirectHandler` turned the 3xx into an HTTPError. Never
            # follow it (and never forward the Authorization header): report a
            # transport error the caller retries/fails on.
            return 0, None, (f"HTTP {e.code} redirect refused: the endpoint tried "
                             f"to forward the request (and its credentials) to "
                             f"another URL")
        try:
            raw = _read_capped(e).decode("utf-8", "replace")
        except ValueError as read_exc:
            return 0, None, str(read_exc)
        except (http.client.HTTPException, OSError) as read_exc:
            return 0, None, (f"could not read the HTTP {e.code} response body: "
                             f"{type(read_exc).__name__}: {read_exc}")
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            body = raw
        return e.code, body, ""
    except (urllib.error.URLError, OSError, TimeoutError,
            http.client.HTTPException) as e:
        # BadStatusLine/IncompleteRead are HTTPException, not OSError; left
        # uncaught they escaped chat/probe as a traceback instead of a retryable
        # transport error.
        return 0, None, f"{type(e).__name__}: {e}"


def _request_with_retry(
    method: str,
    url: str,
    payload: dict = None,
    api_key: str = "",
    timeout: float = 10.0,
) -> tuple:
    """(status, body, error), retrying per-LLM-call failures with backoff."""
    schedule = rt.RETRY_SCHEDULE
    attempt = 0
    while True:
        status, body, err = _request(
            method, url, payload=payload, api_key=api_key, timeout=timeout
        )
        retryable = ((bool(err) and not _permanent_transport_error(err))
                     or status in schedule.retryable_statuses)
        if not retryable or attempt >= schedule.max_retries:
            return status, body, err
        attempt += 1
        delay = schedule.delay(attempt)
        print(
            "[paper-qwen] %s %s failed (%s); retry %d/%d in %.0fs"
            % (method, url.rsplit("/", 1)[-1], err or "HTTP %s" % status,
               attempt, schedule.max_retries, delay),
            file=sys.stderr,
            flush=True,
        )
        time.sleep(delay)


def probe_endpoint(cfg: dict, timeout: float = 4.0) -> tuple:
    """(ok, model_ids, error) from GET {base}/models."""
    status, body, err = _request("GET", _request_url(cfg["base_url"], "/models"),
                                 api_key=cfg["api_key"], timeout=timeout)
    if err or status != 200 or not isinstance(body, dict):
        return False, [], err or f"HTTP {status}: {str(body)[:160]}"
    data = body.get("data")
    if not isinstance(data, list):
        return False, [], ("the endpoint /models listing has no data list; expected an "
                           "OpenAI-compatible {\"data\": [...]} document")
    ids = [str(m.get("id")) for m in data if isinstance(m, dict) and m.get("id")]
    return True, ids, ""


def _port_open(host: str, port: str, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def _stop_tunnel() -> None:
    global _TUNNEL, _TUNNEL_STDERR
    if _TUNNEL is not None:
        try:
            _TUNNEL.terminate()
            _TUNNEL.wait(timeout=5)
        except (OSError, subprocess.SubprocessError):
            try:
                _TUNNEL.kill()
                # Reap the killed child: clearing the Popen object without a
                # wait left a zombie until an unrelated Popen operation (F093).
                _TUNNEL.wait(timeout=5)
            except (OSError, subprocess.SubprocessError):
                pass
        _TUNNEL = None
    if _TUNNEL_STDERR is not None:
        try:
            _TUNNEL_STDERR.close()
        except OSError:
            pass
        _TUNNEL_STDERR = None


def _local_tunnel_url(cfg: dict) -> str:
    """The URL the local end of the ssh forward actually listens on."""
    parsed = urllib.parse.urlsplit(str(cfg["base_url"]))
    path = parsed.path.rstrip("/")
    # Keep the endpoint's query/fragment: `_request_url` preserves them, so
    # dropping them here made tunneled requests lose the same model/query
    # parameters the direct path sent (F177).
    return urllib.parse.urlunsplit(
        (parsed.scheme or "http", "127.0.0.1:%s" % cfg["local_port"], path,
         parsed.query, parsed.fragment)
    )


def ensure_tunnel(cfg: dict, log=None) -> str:
    """Make the endpoint reachable; return "" or an error message.

    If it is already reachable, nothing is started (the operator's tunnel is
    left alone). Otherwise an ssh local-forward is started, waited for, and
    terminated at process exit. All progress goes to stderr: the harness's
    stdout is the session transcript (and `dsh --json` is a JSON-lines stream).
    """
    if log is None:
        def log(msg):
            print(msg, file=sys.stderr)
    global _TUNNEL, _TUNNEL_STDERR
    ok, ids, err = probe_endpoint(cfg)
    mode = str(cfg.get("tunnel") or "auto").strip().lower()
    if mode not in ("auto", "off", "0", "false", "no", "require"):
        # The CLI restricts --tunnel, but PAPER_QWEN_TUNNEL is not validated:
        # `PAPER_QWEN_TUNNEL=banana` used to fall through and start an ssh
        # tunnel. An operator typo must fail, not silently pick a mode.
        return (f"invalid PAPER_QWEN_TUNNEL value {cfg.get('tunnel')!r}: use "
                f"auto, off or require")
    if ok:
        # "Already reachable" is success in EVERY mode: `require` means do not
        # silently fall back to a direct connection when no tunnel exists, not
        # "refuse a working endpoint". The old branch logged and continued, then
        # failed with "port already listening" -- the opposite of the documented
        # behaviour (the 2026-10-28 audit's F72).
        log(f"[qwen] endpoint reachable: {cfg['base_url']} (models: "
            f"{', '.join(ids) or '(none)'})")
        if mode == "require":
            log("[qwen] --tunnel require: the endpoint is already reachable, so no "
                "ssh tunnel is started (nothing to require)")
        return ""
    if mode in ("off", "0", "false", "no"):
        return (f"qwen endpoint {cfg['base_url']} is not reachable and "
                f"PAPER_QWEN_TUNNEL=off: {err}")
    if not shutil.which("ssh"):
        return "qwen endpoint is not reachable and `ssh` is not on PATH"
    if _port_open("127.0.0.1", cfg["local_port"]):
        return (f"port {cfg['local_port']} is already listening but "
                f"{cfg['base_url']}/models did not answer ({err}); another "
                f"service may own the port -- stop it or change "
                f"PAPER_QWEN_TUNNEL_LOCAL")
    tunnel_url = _local_tunnel_url(cfg)
    cmd = ["ssh", "-p", cfg["ssh_port"], "-N",
           "-o", "BatchMode=yes", "-o", "ExitOnForwardFailure=yes",
           "-o", "ServerAliveInterval=30",
           "-L", f"{cfg['local_port']}:{cfg['remote']}", cfg["ssh_host"]]
    _TUNNEL_STDERR = tempfile.TemporaryFile(mode="w+b")
    try:
        _TUNNEL = subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                   stderr=_TUNNEL_STDERR)
    except OSError as e:
        _stop_tunnel()
        return f"could not start the qwen ssh tunnel: {type(e).__name__}: {e}"
    atexit.register(_stop_tunnel)
    deadline = time.time() + 20
    while time.time() < deadline:
        if _TUNNEL.poll() is not None:
            break
        ok, ids, err = probe_endpoint(dict(cfg, base_url=tunnel_url), timeout=2.0)
        if ok:
            # The forward listens on local_port, which need not equal the port in
            # the configured base_url; the harness must talk to the port that is
            # actually forwarded, not the URL that was probed before the tunnel.
            cfg["base_url"] = tunnel_url
            log(f"[qwen] started ssh tunnel pid {_TUNNEL.pid}: "
                f"localhost:{cfg['local_port']} -> {cfg['ssh_host']}:"
                f"{cfg['ssh_port']} -> {cfg['remote']}; models: {', '.join(ids)}")
            _TUNNEL_STDERR.seek(0)
            return ""
        time.sleep(0.4)
    detail = ""
    if _TUNNEL_STDERR is not None:
        try:
            _TUNNEL_STDERR.seek(0)
            detail = _TUNNEL_STDERR.read().decode("utf-8", "replace").strip()
        except OSError:
            detail = ""
    _stop_tunnel()
    return (f"could not establish the qwen tunnel `{' '.join(cmd)}`"
            + (f": {detail[:400]}" if detail else f": {err}")
            + ". Run the tunnel manually and retry, or set PAPER_QWEN_TUNNEL=off "
              "once it is up.")


def check_tools(cfg: dict, timeout: float = 30.0) -> tuple:
    """(supported, detail) for tool_choice=auto on the chat endpoint."""
    payload = {
        "model": cfg["model"],
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_tokens": 8,
        "tools": [{"type": "function", "function": {
            "name": "ping", "description": "ping",
            "parameters": {"type": "object", "properties": {}}}}],
        "tool_choice": "auto",
    }
    status, body, err = _request("POST", _request_url(cfg["base_url"], "/chat/completions"),
                                 payload=payload, api_key=cfg["api_key"],
                                 timeout=timeout)
    if err:
        return False, err
    if status == 200:
        return True, "tool_choice=auto accepted"
    return False, f"HTTP {status}: {json.dumps(body)[:300] if not isinstance(body, str) else body[:300]}"


def codex_argv(cfg: dict, extra: list = None) -> list:
    """`codex exec` with a custom qwen provider route.

    The installed codex (0.163) accepts only `wire_api = "responses"`; the vLLM
    server exposes `/v1/responses`, so the route is wired to that API. Qwen
    rejects codex's `max` reasoning effort; the adapter defaults to the
    balanced `medium` and passes it explicitly.
    """
    overrides = [
        'model_provider="qwen"',
        rt._codex_config("model", cfg["model"]),
        rt._codex_config("model_providers.qwen.name",
                         "Qwen vLLM (%s)" % cfg["model"]),
        rt._codex_config("model_providers.qwen.base_url", cfg["base_url"]),
        'model_providers.qwen.env_key="PAPER_QWEN_API_KEY"',
        'model_providers.qwen.wire_api="responses"',
        # qwen3.8-27b is not in Codex's built-in catalog, so the provider must
        # declare the deployment's window explicitly or Codex applies its own
        # default (the dots adapter does the same for its model).
        f'model_context_window={int(cfg.get("context_window") or DEFAULT_CONTEXT_WINDOW)}',
        f'model_reasoning_effort="{cfg["effort"]}"',
    ]
    argv = ["codex", "exec"]
    for value in overrides:
        argv += ["-c", value]
    # `extra` is already an argv fragment (codex_mcp_overrides returns
    # `-c VALUE` pairs); append it verbatim so the final prompt `-` stays last.
    argv += [str(v) for v in (extra or [])]
    argv += ["-"]
    return argv


def dsh_patch_text(cfg: dict) -> str:
    """The provider route, generated by the shared model runtime."""
    return rt.dsh_patch_text(
        _selection(cfg),
        raw_model=cfg["model"],
        effort_override=cfg.get("effort"),
        base_url_override=cfg["base_url"],
        context_window_override=cfg["context_window"],
        max_tokens_override=cfg["max_tokens"],
    )


def claude_argv(cfg: dict) -> list:
    """`claude --print` against vLLM's Anthropic Messages endpoint."""
    return ["claude", "--permission-mode", "bypassPermissions", "--print"]


def claude_env(cfg: dict) -> dict:
    """Point Claude Code at the same vLLM server (Anthropic Messages)."""
    root = cfg["base_url"]
    # Split before trimming /v1 on the first of ?/#: a query parameter or
    # fragment made endswith("/v1") false and left /v1 in ANTHROPIC_BASE_URL
    # (F115/F59).
    _cut = len(root)
    for _sep in ("?", "#"):
        _i = root.find(_sep)
        if 0 <= _i < _cut:
            _cut = _i
    _path, _rest = root[:_cut], root[_cut:]
    if _path.endswith("/v1"):
        _path = _path[:-3]
    root = _path + _rest
    env = dict(
        os.environ,
        ANTHROPIC_BASE_URL=root,
        ANTHROPIC_AUTH_TOKEN=cfg["api_key"] or "dummy",
        ANTHROPIC_API_KEY=cfg["api_key"] or "dummy",
        ANTHROPIC_MODEL=cfg["model"],
        ANTHROPIC_DEFAULT_SONNET_MODEL=cfg["model"],
        ANTHROPIC_DEFAULT_OPUS_MODEL=cfg["model"],
        ANTHROPIC_DEFAULT_HAIKU_MODEL=cfg["model"],
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
    )
    # Claude Code ignores a level outside its own vocabulary; ``_claude_code_effort``
    # translates the adapter's wire level (``off``/``xhigh`` have no Claude Code
    # spelling) and returns "" when there is nothing to set.
    effort = rt._claude_code_effort(cfg.get("effort"))
    if effort:
        env["CLAUDE_CODE_EFFORT_LEVEL"] = effort
    return env


def ensure_dsh_home() -> tuple:
    global _DSH_HOME_TMP
    home, error, temporary = paper_dsh_runtime.prepare_dsh_home("qwen")
    if temporary is not None:
        _DSH_HOME_TMP = temporary
    return home, error


def _cleanup() -> None:
    global _DSH_HOME_TMP, _PATCH_TMP
    _stop_tunnel()
    if _DSH_HOME_TMP is not None:
        shutil.rmtree(_DSH_HOME_TMP, ignore_errors=True)
        _DSH_HOME_TMP = None
    if _PATCH_TMP is not None:
        try:
            Path(_PATCH_TMP).unlink()
        except OSError:
            pass
        _PATCH_TMP = None


def dsh_argv(cfg: dict) -> tuple:
    """(argv, env, error) for `dsh --profile headless --patch ... --json -`."""
    global _PATCH_TMP
    home, err = ensure_dsh_home()
    if err:
        return [], {}, err
    try:
        fd, patch = tempfile.mkstemp(prefix="paper-qwen-", suffix=".patch.yml")
    except OSError as exc:
        return [], {}, f"could not create the DSH patch file: {exc}"
    # Record the path BEFORE writing: a failed write is then cleaned up by
    # `_cleanup()` instead of leaving a partial patch behind (F80).
    _PATCH_TMP = patch
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(dsh_patch_text(cfg))
    except rt.ConfigError as exc:
        # An operator-settable context/max-token combination is a clean
        # configuration error, not a traceback out of main() (F67).
        return [], {}, str(exc)
    except OSError as exc:
        return [], {}, f"could not write the DSH patch file: {exc}"
    env = dict(os.environ, DSH_HOME=home, PAPER_QWEN_API_KEY=cfg["api_key"])
    return (_build_dsh_argv(patch_path=patch, extra_args=("-",)), env, "")


def _chat_output_budget(cfg: dict, prompt: str, system: str = "") -> int:
    """The single-shot output cap, or 0 when the prompt cannot fit."""
    return completion_budget(
        int(cfg.get("context_window") or 0),
        int(cfg.get("chat_max_tokens") or cfg["max_tokens"]),
        len(prompt) + len(system),
    )


def _chat_message_problem(problem) -> str:
    """The adapter's wording for a classified, non-deliverable answer.

    ``agent_common.chat.classify_answer`` names the failure; this keeps the two
    messages the paper-refine regression tests pin (F-203 "empty" and F30
    "length") while the classifier decides WHICH failure it is.
    """
    if problem.kind == ANSWER_EMPTY:
        return ("empty chat content: the response carried no final answer "
                "(%s)" % problem.message)
    if problem.kind == ANSWER_REASONING_STARVED:
        return ("empty chat content: the completion budget was consumed by the "
                "reasoning channel (%s)" % problem.message)
    return problem.message


def _chat_call(cfg: dict, messages: list, budget: int, *, thinking: bool):
    """One chat completion: ``(choice, error)``.

    ``thinking=False`` disables the same channel the endpoint enables with
    ``enable_thinking``; it is the retry after a starved answer.
    """
    payload = {"model": cfg["model"], "messages": messages,
               "temperature": 0, "max_tokens": budget,
               # The chat budget above covers the thinking trace plus the
               # answer; with thinking off the whole budget is answer.
               "chat_template_kwargs": {"enable_thinking": bool(thinking)}}
    status, body, err = _request_with_retry(
        "POST", _request_url(cfg["base_url"], "/chat/completions"),
        payload=payload, api_key=cfg["api_key"], timeout=600.0)
    if err or status != 200 or not isinstance(body, dict):
        return None, err or f"HTTP {status}: {str(body)[:400]}"
    try:
        return body["choices"][0], ""
    except (KeyError, IndexError, TypeError, AttributeError):
        return None, f"unexpected chat response: {json.dumps(body)[:400]}"


def chat_text(cfg: dict, prompt: str, system: str = "") -> tuple:
    """(text, error) from one /v1/chat/completions call.

    A completion that spends the whole budget on its reasoning channel and
    returns no answer (``finish_reason="length"`` with an empty ``content`` and
    a non-empty ``reasoning_content``) is retried once with thinking disabled.
    That is the failure this endpoint produced on more than 1,800 logged calls
    at the previous default effort, and the only retry that answered; the
    classification is the shared one (``agent_common.chat.classify_answer``), so
    a truncation is still a truncation and is never retried blindly.
    """
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    budget = _chat_output_budget(cfg, prompt, system)
    if budget <= 0:
        return "", ("the prompt does not fit the %s-token context window"
                    % cfg.get("context_window"))
    choice, err = _chat_call(cfg, messages, budget, thinking=True)
    if err:
        return "", err
    # No effort is passed: this adapter always enables thinking, so it has no
    # level to step down from -- the one cheaper state is thinking off.
    problem = classify_answer(choice, budget)
    if problem.kind == ANSWER_REASONING_STARVED:
        retry_choice, retry_err = _chat_call(cfg, messages, budget, thinking=False)
        if retry_err:
            return "", retry_err
        retry_problem = classify_answer(retry_choice, budget)
        if retry_problem.ok:
            return message_text((retry_choice.get("message") or {}).get("content")), ""
        return "", _chat_message_problem(retry_problem)
    if problem.ok:
        # Only the visible content is the answer: a non-empty reasoning channel
        # is an intermediate scratchpad, never the deliverable (F67).
        return message_text((choice.get("message") or {}).get("content")), ""
    if problem.kind == ANSWER_EMPTY:
        # Keep the raw choice in the message: it is the only record of what the
        # endpoint actually sent for an empty answer (the older code printed the
        # whole body here).
        return "", "%s; choice: %s" % (
            _chat_message_problem(problem), json.dumps(choice)[:400])
    return "", _chat_message_problem(problem)


def _print_probe(cfg: dict) -> int:
    ok, ids, err = probe_endpoint(cfg)
    print(f"base_url: {cfg['base_url']}")
    print(f"model:    {cfg['model']}")
    print(f"harness:  {cfg['harness']}")
    print(f"tunnel:   {cfg['tunnel']}")
    if not ok:
        print(f"endpoint: UNREACHABLE ({err})")
        return 1
    print(f"endpoint: reachable; models: {', '.join(ids) or '(none)'}")
    if cfg["model"] not in ids:
        print(f"model:    NOT SERVED (available: {', '.join(ids) or '(none)'})")
        return 1
    supported, detail = check_tools(cfg)
    print(f"tools:    {'accepted' if supported else 'NOT accepted'} ({detail})")
    return 0


def run_dsh_streaming(cmd: list, env: dict) -> tuple:
    return paper_dsh_runtime.run_dsh_streaming(cmd, env, "qwen")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--harness",
                   choices=("codex", "gpt-codex", "dsh", "claude", "claude-code", "chat"),
                   type=_normalize_harness, default=None,
                   help="which harness to point at qwen (default: PAPER_QWEN_HARNESS or codex)")
    p.add_argument("--model", default=None)
    p.add_argument("--base-url", default=None)
    p.add_argument("--api-key", default=None)
    p.add_argument("--reasoning-effort", choices=rt.REASONING_EFFORT_LEVELS,
                   default=None)
    p.add_argument("--tunnel", choices=("auto", "off", "require"), default=None)
    p.add_argument("--ssh-host", default=None)
    p.add_argument("--ssh-port", default=None)
    p.add_argument("--local-port", default=None)
    p.add_argument("--remote", default=None)
    p.add_argument("--codex-extra-args", default=None,
                   help="JSON list of extra `codex exec` argv values (MCP approvals)")
    p.add_argument("--system", default="", help="chat-mode system prompt")
    p.add_argument("--probe", action="store_true",
                   help="print endpoint/model/tool support and exit")
    p.add_argument("--check-tools", action="store_true",
                   help="exit 0/1 on whether tool_choice=auto is accepted")
    p.add_argument("--require-tools", action="store_true",
                   help="fail instead of warning when tool calls are unsupported")
    p.add_argument("--chat", action="store_true",
                   help="read a prompt from stdin and print one chat completion")
    args = p.parse_args(argv)
    try:
        cfg = config(args)
    except rt.ConfigError as e:
        print(f"qwen: {e}", file=sys.stderr)
        return 2
    atexit.register(_cleanup)
    if cfg["harness"] not in ("codex", "dsh", "claude", "chat"):
        print(f"qwen: unknown harness {cfg['harness']!r}; use codex, dsh, claude or chat",
              file=sys.stderr)
        return 2
    if args.probe:
        # Diagnostics must run BEFORE the reachability gate: otherwise the
        # `endpoint: UNREACHABLE` / `model: NOT SERVED` report could never print.
        return _print_probe(cfg)
    err = ensure_tunnel(cfg)
    if err:
        print(f"qwen: {err}", file=sys.stderr)
        return 2
    ok, ids, perr = probe_endpoint(cfg)
    if not ok:
        print(f"qwen: endpoint {cfg['base_url']} did not answer: {perr}",
              file=sys.stderr)
        return 2
    if cfg["model"] not in ids:
        print(f"qwen: model {cfg['model']!r} is not served (available: "
              f"{', '.join(ids) or '(none)'})", file=sys.stderr)
        return 2
    if args.check_tools:
        supported, detail = check_tools(cfg)
        print(f"qwen tools: {'accepted' if supported else 'NOT accepted'} ({detail})")
        return 0 if supported else 1
    if args.chat or cfg["harness"] == "chat":
        prompt = sys.stdin.read() if not sys.stdin.isatty() else ""
        if not prompt.strip():
            print("qwen: chat mode needs a prompt on stdin", file=sys.stderr)
            return 2
        text, cerr = chat_text(cfg, prompt, system=args.system)
        if cerr:
            print(f"qwen: chat failed: {cerr}", file=sys.stderr)
            return 2
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")
        return 0
    # dsh always sends tool definitions, so its failure is certain (and wastes a
    # full session) when the server rejects auto tool choice. Probe it once and
    # warn; a codex session is left to the harness (its Responses request may
    # not include tools until the model asks).
    need_tool_probe = (args.check_tools or args.require_tools or cfg["check_tools"]
                       or cfg["require_tools"] or cfg["harness"] == "dsh")
    if need_tool_probe:
        supported, detail = check_tools(cfg)
        if not supported:
            msg = (f"the qwen endpoint does not accept tool_choice=auto ({detail}). "
                   f"An agentic {cfg['harness']} session will fail when it needs a "
                   f"tool. Start vLLM with `--enable-auto-tool-choice "
                   f"--tool-call-parser <parser>` (and the model's tool template), "
                   f"or use `--harness chat` for text-only calls.")
            if args.require_tools or cfg["require_tools"]:
                print(f"qwen: {msg}", file=sys.stderr)
                return 2
            print(f"[qwen] WARNING: {msg}", file=sys.stderr)
    env = dict(os.environ, PAPER_QWEN_API_KEY=cfg["api_key"],
               QWEN_API_KEY=cfg["api_key"])
    if cfg["harness"] == "codex":
        extra = []
        if args.codex_extra_args:
            try:
                extra = json.loads(args.codex_extra_args)
            except ValueError:
                print("qwen: --codex-extra-args must be a JSON list", file=sys.stderr)
                return 2
            if not isinstance(extra, list):
                print("qwen: --codex-extra-args must be a JSON list", file=sys.stderr)
                return 2
        cmd = codex_argv(cfg, extra=extra)
        print(f"[qwen] {cfg['base_url']} model={cfg['model']} harness=codex "
              f"effort={cfg['effort']}", file=sys.stderr)
    elif cfg["harness"] == "dsh":
        cmd, denv, derr = dsh_argv(cfg)
        if derr:
            print(f"qwen: {derr}", file=sys.stderr)
            return 2
        env.update(denv)
        print(f"[qwen] {cfg['base_url']} model={cfg['model']} harness=dsh "
              f"effort={cfg['effort']}", file=sys.stderr)
    elif cfg["harness"] == "claude":
        cmd = claude_argv(cfg)
        env = claude_env(cfg)
        print(f"[qwen] {cfg['base_url']} model={cfg['model']} harness=claude "
              f"effort={cfg['effort']}", file=sys.stderr)
    else:
        print(f"qwen: unknown harness {cfg['harness']!r}", file=sys.stderr)
        return 2
    try:
        if cfg["harness"] == "dsh":
            # `dsh --json` can end a turn with a provider error and still exit
            # 0; the wrapper must surface that to the pipeline as a failure.
            # The stream is echoed as it arrives and never buffered whole (F27).
            rc, turn_failed = run_dsh_streaming(cmd, env)
            if turn_failed:
                print("qwen: dsh ended the turn with an error (see the JSON event "
                      "stream above)", file=sys.stderr)
                return int(rc or 0) or 2
            return int(rc or 0)
        proc = subprocess.run(cmd, stdin=sys.stdin, stdout=sys.stdout,
                              stderr=sys.stderr, env=env)
    except FileNotFoundError:
        print(f"qwen: the {cfg['harness']} executable is not on PATH", file=sys.stderr)
        return 127
    return int(proc.returncode or 0)


if __name__ == "__main__":
    sys.exit(main())
