#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Native model router for the paper-refine pipeline (`--agent-model`).

The pipeline normally launches a coding harness (`codex exec`, `dsh
--profile headless`, `claude --print`). This adapter keeps that harness and
selects one of the native provider models:

    deepseek-flash   DeepSeek Flash (via DeepSeek's Responses/Anthropic APIs
                     or the harness's own DeepSeek route)
    gpt-sol          GPT Sol       (latest: gpt-6.1-sol)
    gpt-terra        GPT Terra     (latest: gpt-6.1-terra)
    claude-opus      Claude Opus   (latest: the `opus` alias / claude-opus-5-5)
    claude-sonnet    Claude Sonnet (latest: the `sonnet` alias / claude-sonnet-5-5)

It is selected by the pipeline's `--agent-harness` + `--agent-model` pair; the
legacy `--agent codex|claude|dsh` shortcuts use their old commands instead.
The local/hosted provider adapters (`--agent-model qwen38-27b` and
`--agent-model dots3-note-preview`) are separate modules.

Per-harness configuration:

    dsh          a `llm-pi-ai` `agent-default-model` patch selects
                 deepseek-official/deepseek-flash, openai/<gpt id>, or
                 anthropic/<claude id>; the harness's own home and credentials
                 are used (no key is copied into the patch).
    gpt-codex    gpt models use `codex exec -m <id>`; deepseek-flash uses
                 DeepSeek's documented Responses API as a custom provider
                 (`https://api.deepseek.com`, DEEPSEEK_API_KEY).
    claude-code  claude models use `--model opus|sonnet`; deepseek-flash uses
                 DeepSeek's documented Anthropic-compatible endpoint
                 (`https://api.deepseek.com/anthropic`, DEEPSEEK_API_KEY).

The cross-provider pairs the wire protocols do not support (GPT through Claude
Code, Claude through Codex) are refused by the pipeline before a session
starts; this adapter refuses them too if invoked directly.
"""
from __future__ import annotations

import argparse
import atexit
import contextlib
import http.client
import http.server
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from agent_common import model_runtime as rt
    from agent_common import proxy as _agent_common_proxy
except ImportError:  # a test loader may not put the submodule root on sys.path
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent / "agent-common"))
    from agent_common import model_runtime as rt
    from agent_common import proxy as _agent_common_proxy

from agent_common.agent_cli import build_dsh_argv as _build_dsh_argv
# These scripts are also loaded by absolute filename by the test runner.
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import paper_dsh_runtime
finally:
    sys.path.pop(0)

MAX_DSH_LINE_BYTES = paper_dsh_runtime.MAX_DSH_LINE_BYTES

DEFAULT_HARNESS = rt.DEFAULT_AGENT_HARNESS
DEFAULT_MODEL = "deepseek-flash"

MODELS = {
    name: {
        "id": info.get("id") or name,
        "family": info.get("family") or "",
        "dsh_provider": info.get("dsh_provider"),
        "context": int(info.get("context_window") or 0),
        "max_tokens": int(info.get("max_tokens") or 0),
        "label": info.get("label") or name,
        "alias": info.get("alias"),
    }
    for name, info in rt.AGENT_MODELS.items()
}
MODELS["default"] = {
    "id": "default",
    "family": "default",
    "dsh_provider": None,
    "context": None,
    "max_tokens": None,
    "label": "Harness default",
    "alias": None,
}
HARNESSES = rt.AGENT_HARNESS_CHOICES
_COMPATIBLE = {
    name: set(info.get("harnesses") or ())
    for name, info in rt.AGENT_MODELS.items()
}
_COMPATIBLE["default"] = set(HARNESSES)
DEFAULT_MODEL = rt.DEFAULT_AGENT_MODEL
DEFAULT_ENDPOINT_CONTEXT = rt.DEFAULT_ENDPOINT_CONTEXT
DEFAULT_ENDPOINT_MAX_TOKENS = rt.DEFAULT_ENDPOINT_MAX_TOKENS

#: One JSON event line larger than this is discarded (matches the shared
#: stream readers in the qwen/dots adapters; this router lacked the constant).

_DSH_HOME_TMP = None
_PATCH_TMP = None
_PROXY_SERVER = None
_PROXY_THREAD = None
_PROXY_BASE = None


def _env(name: str, default: str = "") -> str:
    val = os.environ.get(name)
    return val if val not in (None, "") else default


def _int_env(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except (TypeError, ValueError):
        return default


def _choice(value) -> str:
    return str(value).strip().lower().replace("_", "-").replace(" ", "-")


def _endpoint_base(url: str) -> str:
    """The DSH provider base URL for a chat-completions endpoint.

    `https://host/v1/chat/completions` -> `https://host/v1`; DSH appends
    `/chat/completions` itself. Query/fragment are dropped, but a `model=` query
    parameter is preserved as the model name by `_endpoint_model`.
    """
    try:
        # The shared parser enforces the port range and strips userinfo, so a
        # malformed or credential-bearing URL is a usage error here instead of
        # an uncaught ConfigError later in the run.
        return rt.endpoint_base(url)
    except rt.ConfigError:
        return ""


def _endpoint_query_model(url: str) -> str:
    try:
        values = urllib.parse.parse_qs(urllib.parse.urlsplit(str(url)).query)
    except ValueError:
        return ""
    return str((values.get("model") or [""])[0]).strip()


def _endpoint_catalog(cfg: dict) -> list:
    """The endpoint's /models entries ([] when it exposes no listing).

    A 404/405 means the endpoint serves no listing and returns []; any other
    probe failure raises `rt._EndpointProbeError`, so a bad key, a 5xx or a
    redirect is not reported as "the endpoint lists no models". The shared
    probe also refuses redirects so the Bearer key never reaches the Location
    host.
    """
    base = cfg["base_url"]
    if not base:
        return []
    return rt._endpoint_catalog(base, cfg.get("api_key") or "", timeout=10.0)


def _endpoint_context(catalog: list, model: str):
    """The context window the endpoint advertises for `model`, when it does."""
    for entry in catalog:
        if str(entry.get("id")) != str(model):
            continue
        for key in ("context_length", "max_model_len", "context_window",
                    "max_context_tokens", "max_input_tokens"):
            value = entry.get(key)
            # Require an exact integer: bool/float/string coercion turned True
            # into 1 token and truncated 10.9; inf also leaked OverflowError.
            if type(value) is not int:
                continue
            if value > 0:
                return value
    return None


def resolve_endpoint_model(cfg: dict, report_probe_error: bool = False) -> tuple:
    """(model_name, error) for a custom endpoint; '' on success."""
    if cfg.get("model_name"):
        try:
            catalog = _endpoint_catalog(cfg)
        except rt._EndpointProbeError as exc:
            if report_probe_error:
                return cfg["model_name"], str(exc)
            # The model is named explicitly, so a failed probe only costs the
            # optional context window.
            catalog = []
        context = _endpoint_context(catalog, cfg["model_name"])
        if (context and not os.environ.get("PAPER_AGENT_CONTEXT_WINDOW")
                and not cfg.get("context_explicit")):
            cfg["context"] = context
            # The discovered window is now authoritative: dsh_patch_text only
            # forwards an explicit context, so without this marker the patch
            # silently fell back to the 32768 default.
            cfg["context_explicit"] = True
        return cfg["model_name"], ""
    query_model = _endpoint_query_model(cfg.get("endpoint") or "")
    if query_model:
        return query_model, ""
    try:
        catalog = _endpoint_catalog(cfg)
    except rt._EndpointProbeError as exc:
        return "", str(exc)
    models = [str(m.get("id")) for m in catalog]
    if len(models) == 1:
        context = _endpoint_context(catalog, models[0])
        if (context and not os.environ.get("PAPER_AGENT_CONTEXT_WINDOW")
                and not cfg.get("context_explicit")):
            cfg["context"] = context
            cfg["context_explicit"] = True
        return models[0], ""
    if len(models) > 1:
        return "", (f"the endpoint lists {len(models)} models ({', '.join(models[:8])}"
                    f"{'...' if len(models) > 8 else ''}); pass --agent-model-name "
                    f"(or PAPER_AGENT_MODEL_NAME) to choose one")
    print("model: the endpoint did not list its models; sending model='default' "
          "(pass --agent-model-name if the provider requires a specific id)",
          file=sys.stderr)
    return "default", ""


def config(args=None) -> dict:
    """Resolve the effective harness/model/endpoint configuration (args > env)."""
    args = args or argparse.Namespace()
    harness = (getattr(args, "harness", None)
               or _env("PAPER_AGENT_HARNESS", DEFAULT_HARNESS))
    harness = str(harness).strip().lower().replace("_", "-").replace(" ", "-")
    explicit_model = getattr(args, "model", None)
    endpoint = (getattr(args, "endpoint", None)
                or _env("PAPER_AGENT_MODEL_ENDPOINT", "")).strip()
    # `args > env` is the documented precedence: an explicit --model must not
    # be silently overridden by the AMBIENT endpoint variable (F53).
    if explicit_model and not getattr(args, "endpoint", None):
        endpoint = ""
    api_key_env = (getattr(args, "api_key_env", None)
                   or _env("PAPER_AGENT_MODEL_API_KEY_ENV",
                           "PAPER_AGENT_MODEL_API_KEY"))
    api_key = os.environ.get(api_key_env, "")
    # The override is only sent when the operator explicitly supplied it; a
    # model's catalog capacity is not an override (the shared runtime now
    # refuses overrides on providers where it owns the capacities).
    _max_tokens_explicit_endpoint = bool(
        getattr(args, "max_tokens", None)
        or os.environ.get("PAPER_AGENT_MAX_TOKENS"))
    if endpoint:
        return {
            "harness": harness,
            "endpoint": endpoint,
            "base_url": _endpoint_base(endpoint),
            "api_key_env": api_key_env,
            "api_key": api_key,
            "model": "custom-endpoint",
            "model_name": (getattr(args, "model_name", None)
                           or _env("PAPER_AGENT_MODEL_NAME", "")).strip(),
            "id": "custom-endpoint",
            "family": "endpoint",
            "label": "Custom API endpoint",
            "context": _int_env("PAPER_AGENT_CONTEXT_WINDOW",
                                DEFAULT_ENDPOINT_CONTEXT),
            "max_tokens": _int_env("PAPER_AGENT_MAX_TOKENS",
                                   DEFAULT_ENDPOINT_MAX_TOKENS),
            "max_tokens_explicit": _max_tokens_explicit_endpoint,
            "deepseek_key": _env("DEEPSEEK_API_KEY") or _env("PAPER_DEEPSEEK_API_KEY"),
        }
    model = (explicit_model
             or _env("PAPER_AGENT_MODEL", DEFAULT_MODEL))
    model = str(model).strip().lower().replace("_", "-").replace(" ", "-")
    info = MODELS.get(model) or {}
    if model == "default":
        info = {"id": "default", "family": "default", "label": "Harness default"}
    return {
        "harness": harness,
        "endpoint": "",
        "base_url": "",
        "api_key_env": api_key_env,
        "api_key": api_key,
        "model": model,
        "model_name": "",
        "id": info.get("id") or model,
        "family": info.get("family") or "",
        "label": info.get("label") or model,
        "context": info.get("context"),
        "max_tokens": info.get("max_tokens"),
        "max_tokens_explicit": bool(getattr(args, "max_tokens", None)),
        "deepseek_key": _env("DEEPSEEK_API_KEY") or _env("PAPER_DEEPSEEK_API_KEY"),
    }


def _selection(cfg: dict):
    """The shared selection for this configuration (cached on the dict)."""
    cached = cfg.get("_selection")
    if cached is not None:
        return cached
    if cfg.get("family") == "endpoint":
        selection = rt.resolve_agent_selection(
            harness=cfg["harness"],
            model=cfg.get("endpoint") or "",
            api_key=cfg.get("api_key"),
            model_name=cfg.get("model_name") or "",
        )
    else:
        selection = rt.resolve_agent_selection(
            harness=cfg["harness"],
            model=cfg.get("model"),
        )
    cfg["_selection"] = selection
    return selection


def _pair_problem(cfg: dict) -> str:
    if cfg["model"] == "default":
        if cfg["harness"] not in HARNESSES:
            return f"unknown harness {cfg['harness']!r}; use {', '.join(HARNESSES)}"
        return ""
    if cfg["family"] == "endpoint":
        if cfg["harness"] != "dsh":
            return ("a custom --agent-model endpoint is an OpenAI Chat Completions "
                    "URL; only the dsh harness speaks that protocol directly. Use "
                    "--agent-harness dsh.")
        if not cfg.get("endpoint"):
            return "empty custom endpoint URL"
        if not cfg.get("base_url"):
            # The raw value can carry userinfo/query credentials; the message is
            # written to stderr and must not echo them (F002). `redact_endpoint_url`
            # uses `urlsplit`, which raises on an unparsable value (a bad IPv6
            # literal), so a malformed endpoint fell through as a traceback
            # instead of the documented usage error; strip it textually then.
            _endpoint_text = str(cfg.get("endpoint"))
            try:
                _shown = rt.redact_endpoint_url(str(cfg.get('endpoint')))
            except ValueError:
                _shown = rt._safe_endpoint_text(_endpoint_text)
            return (f"cannot parse endpoint URL {_shown!r}: it must be "
                    f"an http(s) URL with a host")
        credential = rt.endpoint_credentials(str(cfg.get("endpoint")))
        if credential:
            return (f"the endpoint URL carries a credential in its {credential}; "
                    f"pass the key with --api-key-env / --agent-model-api-key instead")
        return ""
    if cfg["model"] not in MODELS:
        return f"unknown native model {cfg['model']!r}; use {', '.join(MODELS)}"
    if cfg["harness"] not in HARNESSES:
        return f"unknown harness {cfg['harness']!r}; use {', '.join(HARNESSES)}"
    if cfg["harness"] not in _COMPATIBLE[cfg["model"]]:
        allowed = ", ".join(sorted(_COMPATIBLE[cfg["model"]]))
        return (f"{cfg['model']} cannot run on {cfg['harness']}: that harness does "
                f"not speak a protocol the model serves (supported: {allowed}). "
                f"Choose a supported pair.")
    return ""


def _key_problem(cfg: dict) -> str:
    if cfg["family"] == "endpoint":
        return ""                     # a local endpoint may be keyless
    if cfg["family"] == "deepseek" and cfg["harness"] in ("gpt-codex", "claude-code"):
        if not cfg["deepseek_key"]:
            return ("DEEPSEEK_API_KEY is not set; the DeepSeek Responses/Anthropic "
                    "route needs it. Create a key at "
                    "https://platform.deepseek.com/api_keys and export it.")
    return ""


def deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge `override` into `base` in place and return `base`.

    A missing key in `override` leaves the default untouched; a nested object is
    merged key by key; any other value (including a list or a scalar) replaces
    the default. This is the `--agent-model-prep-json` contract: an incomplete
    object is valid because it only overrides the keys it carries.
    """
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            deep_merge(base[key], value)
        else:
            base[key] = value
    return base


# Reuse the shared prep proxy handler (one source of truth for credential-query
# rejection, Content-Length re-emission and response/exception handling).
# The agent-common runtime is a read-only dependency in this checkout, so the
# upstream error-body cap is applied through the opener wrapper below instead
# of a second handler implementation.
_PREP_OPENER = rt._PREP_OPENER
_PrepProxyHandler = rt._PrepProxyHandler
_MAX_ERROR_BODY_BYTES = 8 * 1024 * 1024


def _read_capped_error_body(exc, limit=None) -> bytes:
    """Read an upstream HTTPError body in bounded chunks, refusing oversize."""
    if limit is None:
        limit = getattr(_agent_common_proxy, "_ERROR_BODY_MAX_BYTES",
                        _MAX_ERROR_BODY_BYTES)
    cap = int(limit)
    chunks = []
    total = 0
    try:
        while True:
            chunk = exc.read(min(65536, max(1, cap - total + 1)))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > cap:
                raise ValueError("upstream error body exceeds %d bytes" % cap)
        return b"".join(chunks)
    finally:
        with contextlib.suppress(OSError):
            exc.close()


class _CappedPrepOpener:
    """Wrap the shared no-redirect opener and bound HTTPError body reads."""

    _paper_refine_capped = True

    def __init__(self, inner):
        self._inner = inner

    def open(self, request, timeout=None):
        try:
            return self._inner.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                raise
            try:
                raw = _read_capped_error_body(exc)
            except (OSError, ValueError, http.client.HTTPException) as read_error:
                raise urllib.error.URLError(
                    "custom endpoint proxy could not read the upstream error "
                    "body: %s" % read_error) from None
            _body = io.BytesIO(raw)
            exc.read = _body.read
            exc.close = _body.close
            raise


if not getattr(_agent_common_proxy._PREP_OPENER, "_paper_refine_capped", False):
    _agent_common_proxy._PREP_OPENER = _CappedPrepOpener(
        _agent_common_proxy._PREP_OPENER)


def start_prep_proxy(target_base: str, prep: dict, target_query: str = "") -> tuple:
    """(base_url, error) for a local proxy that merges `prep` into POST bodies."""
    global _PROXY_BASE
    target = str(target_base or "")
    if target_query:
        target = rt._append_query(target, str(target_query))
    base, error = rt.start_prep_proxy(target, prep)
    if base:
        _PROXY_BASE = base
    return base, error


def stop_prep_proxy() -> None:
    global _PROXY_BASE
    if _PROXY_BASE is not None:
        rt.stop_prep_proxy(_PROXY_BASE)
        _PROXY_BASE = None


def ensure_dsh_home() -> tuple:
    global _DSH_HOME_TMP
    home, error, temporary = paper_dsh_runtime.prepare_dsh_home("model")
    if temporary is not None:
        _DSH_HOME_TMP = temporary
    return home, error


def _cleanup() -> None:
    global _DSH_HOME_TMP, _PATCH_TMP
    stop_prep_proxy()
    if _DSH_HOME_TMP is not None:
        shutil.rmtree(_DSH_HOME_TMP, ignore_errors=True)
        _DSH_HOME_TMP = None
    if _PATCH_TMP is not None:
        try:
            Path(_PATCH_TMP).unlink()
        except OSError:
            pass
        _PATCH_TMP = None


def dsh_patch_text(cfg: dict) -> str:
    """The DSH overlay selecting the provider/model, generated by common."""
    if cfg.get("model") == "default":
        return ""
    selection = _selection(cfg)
    context_override = cfg.get("context") if cfg.get("context_explicit") else None
    max_tokens_override = (cfg.get("max_tokens")
                           if cfg.get("max_tokens_explicit") else None)
    provider_override = None
    if cfg.get("family") == "deepseek":
        provider_override = _env("PAPER_DSH_DEEPSEEK_PROVIDER", "") or None
    return rt.dsh_patch_text(
        selection,
        base_url_override=cfg.get("dsh_base_url") or None,
        context_window_override=context_override,
        max_tokens_override=max_tokens_override,
        provider_override=provider_override,
        endpoint_api_key_env=cfg.get("api_key_env"),
    )


def dsh_argv(cfg: dict) -> tuple:
    """(argv, env, error) for `dsh --profile headless --patch ... --json -`."""
    global _PATCH_TMP
    home, err = ensure_dsh_home()
    if err:
        return [], {}, err
    try:
        text = dsh_patch_text(cfg)
    except rt.ConfigError as exc:
        # An operator-settable context/max-token combination is a clean
        # configuration error, not a traceback out of main() (F67).
        return [], {}, str(exc)
    patch = ""
    if text:
        try:
            fd, patch = tempfile.mkstemp(prefix="paper-model-", suffix=".patch.yml")
        except OSError as exc:
            return [], {}, f"could not create the DSH patch file: {exc}"
        # Record the path BEFORE writing: a failed write is then cleaned up by
        # `_cleanup()` instead of leaving a partial patch behind (F80).
        _PATCH_TMP = patch
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
        except OSError as exc:
            return [], {}, f"could not write the DSH patch file: {exc}"
    env = dict(os.environ, DSH_HOME=home)
    if cfg["family"] == "endpoint":
        env[cfg["api_key_env"]] = cfg.get("api_key") or "dummy"
    elif cfg["deepseek_key"]:
        env.setdefault("DEEPSEEK_API_KEY", cfg["deepseek_key"])
    return (_build_dsh_argv(patch_path=patch or None,
                            session_id=cfg.get("session_id"),
                            extra_args=("-",)), env, "")


def codex_argv(cfg: dict, extra: list = None) -> list:
    """`codex exec` model/provider flags, generated by common.

    The operator's Codex config owns the sandbox/approval policy. Unattended
    paper-refine sessions need `sandbox_mode = "workspace-write"` and
    `approval_policy = "never"` there: Codex 0.174+ no longer forces the
    approval policy, and a non-interactive session cannot answer a request.
    This adapter deliberately does not override the operator's sandbox policy.
    """
    argv = ["codex", "exec"]
    if cfg.get("model") == "default":
        return argv + [str(v) for v in (extra or [])] + ["-"]
    selection = _selection(cfg)
    argv += rt.codex_provider_args(selection, raw_model=cfg.get("id"))
    if cfg.get("family") == "gpt":
        argv += ["-m", str(cfg.get("id") or cfg.get("model"))]
    argv += [str(v) for v in (extra or [])]
    argv += ["-"]
    return argv


def claude_argv(cfg: dict) -> list:
    """`claude --print` model flag, generated by common."""
    argv = ["claude", "--permission-mode", "bypassPermissions", "--print"]
    if cfg.get("model") == "default":
        return argv
    model = rt.claude_model_arg(_selection(cfg))
    if model:
        argv += ["--model", model]
    return argv


def claude_env(cfg: dict) -> dict:
    """The process environment for Claude Code, including provider routing."""
    env = dict(os.environ)
    if cfg.get("model") != "default":
        env.update(rt.claude_environment(_selection(cfg)))
    return env


def run_dsh_streaming(cmd: list, env: dict) -> tuple:
    return paper_dsh_runtime.run_dsh_streaming(cmd, env, "model")


def _print_probe(cfg: dict) -> int:
    binary = {"dsh": "dsh", "gpt-codex": "codex",
              "claude-code": "claude"}.get(cfg["harness"], "")
    print(f"harness: {cfg['harness']}")
    if cfg["family"] == "endpoint":
        print(f"endpoint: {rt.redact_endpoint_url(str(cfg['endpoint']))}")
        print(f"base:    {cfg['base_url']}")
        print(f"model:   {cfg.get('model_name') or '(unresolved)'}")
        print(f"key:     {cfg['api_key_env']} "
              f"{'set' if cfg['api_key'] else 'NOT set (a keyless endpoint is allowed)'}")
        if cfg.get("prep"):
            print(f"prep:    {', '.join(sorted(cfg['prep'])) or '(empty)'}")
    else:
        print(f"model:   {cfg['model']} ({cfg['id']})")
    print(f"binary:  {binary}: {shutil.which(binary) or 'NOT on PATH'}")
    if cfg["family"] == "deepseek" and cfg["harness"] in ("gpt-codex", "claude-code"):
        print(f"key:     DEEPSEEK_API_KEY "
              f"{'set' if cfg['deepseek_key'] else 'NOT set'}")
    problem = _pair_problem(cfg) or _key_problem(cfg) or str(cfg.get("probe_problem") or "")
    if binary and not shutil.which(binary):
        # The probe prints the absence but used to report `problem: none` and
        # exit 0, so an unusable harness passed `--probe` (F090).
        problem = problem or f"{binary} is not on PATH"
    if problem:
        print(f"problem: {problem}")
        return 1
    print("problem: none")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--harness", choices=HARNESSES, type=_choice, default=None,
                   help="dsh | gpt-codex | claude-code (default: PAPER_AGENT_HARNESS)")
    p.add_argument("--model", choices=tuple(MODELS), type=_choice, default=None,
                   help="deepseek-flash | gpt-sol | gpt-terra | claude-opus | claude-sonnet")
    p.add_argument("--endpoint", default=None,
                   help="an http(s) OpenAI-compatible chat-completions endpoint; runs on dsh")
    p.add_argument("--api-key-env", default=None,
                   help="env var holding the custom endpoint's key "
                        "(default: PAPER_AGENT_MODEL_API_KEY)")
    p.add_argument("--model-name", default=None,
                   help="provider model id for a custom endpoint that serves several models")
    p.add_argument("--prep-json", default=None,
                   help="JSON object merged into each request to a custom endpoint "
                        "(incomplete is valid; missing keys keep the harness defaults)")
    p.add_argument("--session-id", default=None,
                   help="continue this exact persisted dsh session; applies only to "
                        "--harness dsh")
    p.add_argument("--context-window", type=int, default=None,
                   help="custom endpoint context window (default: PAPER_AGENT_CONTEXT_WINDOW "
                        "or 32768)")
    p.add_argument("--max-tokens", type=int, default=None,
                   help="custom endpoint output cap (default: PAPER_AGENT_MAX_TOKENS or 8192)")
    p.add_argument("--codex-extra-args", default=None,
                   help="JSON list of extra `codex exec` argv values (MCP approvals)")
    p.add_argument("--probe", action="store_true",
                   help="print the resolved pair/binary/key and exit")
    args = p.parse_args(argv)
    if args.endpoint and args.model:
        print("model: use either --model (a named model) or --endpoint (a custom "
              "URL), not both", file=sys.stderr)
        return 2
    cfg = config(args)
    if args.session_id is not None:
        session_id = str(args.session_id)
        if not session_id:
            print("model: --session-id must be a non-empty exact dsh session id",
                  file=sys.stderr)
            return 2
        if cfg["harness"] != "dsh":
            print("model: --session-id applies only to the dsh harness",
                  file=sys.stderr)
            return 2
        cfg["session_id"] = session_id
    atexit.register(_cleanup)
    cfg["context_explicit"] = bool(
        args.context_window
        or (cfg.get("family") == "endpoint"
            and os.environ.get("PAPER_AGENT_CONTEXT_WINDOW")))
    if args.context_window:
        cfg["context"] = int(args.context_window)
    if args.max_tokens:
        cfg["max_tokens"] = int(args.max_tokens)
    problem = _pair_problem(cfg)
    if problem:
        print(f"model: {problem}", file=sys.stderr)
        return 2
    if cfg["family"] == "endpoint":
        name, err = resolve_endpoint_model(cfg, report_probe_error=bool(args.probe))
        if err:
            if not args.probe:
                print(f"model: {err}", file=sys.stderr)
                return 2
            # --probe is the diagnostic: still print the resolved report and
            # carry the reachability problem into its `problem:` line (F050).
            cfg["probe_problem"] = err
        else:
            cfg["model_name"] = name
            cfg["id"] = name
    raw_prep = (args.prep_json
                or _env("PAPER_AGENT_MODEL_PREP_JSON", ""))
    prep = {}
    if raw_prep:
        try:
            prep = json.loads(raw_prep)
        except ValueError as exc:
            print(f"model: --prep-json is not valid JSON: {exc}", file=sys.stderr)
            return 2
        if not isinstance(prep, dict):
            print("model: --prep-json must be a JSON object", file=sys.stderr)
            return 2
        if cfg["family"] != "endpoint":
            print("model: --prep-json applies only to a custom --endpoint URL",
                  file=sys.stderr)
            return 2
    cfg["prep"] = prep
    if args.probe:
        return _print_probe(cfg)
    problem = _key_problem(cfg)
    if problem:
        print(f"model: {problem}", file=sys.stderr)
        return 2
    env = dict(os.environ)
    if cfg["family"] == "deepseek" and cfg["deepseek_key"]:
        env.setdefault("DEEPSEEK_API_KEY", cfg["deepseek_key"])
    if cfg["harness"] == "dsh":
        if cfg["family"] == "endpoint" and prep:
            _target_query = rt._non_secret_query(cfg.get("endpoint") or "")
            proxy_base, perr = start_prep_proxy(cfg["base_url"], prep,
                                               target_query=_target_query)
            if perr:
                print(f"model: could not start the prep-json proxy: {perr}",
                      file=sys.stderr)
                return 2
            cfg["dsh_base_url"] = proxy_base
            print(f"[model] prep-json proxy for {cfg['base_url']} at {proxy_base} "
                  f"(keys: {', '.join(sorted(prep))})", file=sys.stderr)
        cmd, denv, derr = dsh_argv(cfg)
        if derr:
            print(f"model: {derr}", file=sys.stderr)
            return 2
        env.update(denv)
        label = (f"{cfg['base_url']} model={cfg.get('model_name') or cfg['id']}"
                 if cfg["family"] == "endpoint" else
                 f"{cfg['model']} ({cfg['id']})")
        print(f"[model] {cfg['harness']} {label}", file=sys.stderr)
        try:
            rc, turn_failed = run_dsh_streaming(cmd, env)
        except FileNotFoundError:
            print("model: the dsh executable is not on PATH", file=sys.stderr)
            return 127
        if turn_failed:
            print("model: dsh ended the turn with an error (see the JSON event "
                  "stream above)", file=sys.stderr)
            return int(rc or 0) or 2
        return int(rc or 0)
    if cfg["harness"] == "gpt-codex":
        extra = []
        if args.codex_extra_args:
            try:
                extra = json.loads(args.codex_extra_args)
            except ValueError:
                print("model: --codex-extra-args must be a JSON list", file=sys.stderr)
                return 2
            if not isinstance(extra, list):
                print("model: --codex-extra-args must be a JSON list", file=sys.stderr)
                return 2
        cmd = codex_argv(cfg, extra=extra)
        print(f"[model] {cfg['harness']} {cfg['model']} ({cfg['id']})",
              file=sys.stderr)
        try:
            proc = subprocess.run(cmd, stdin=sys.stdin, stdout=sys.stdout,
                                  stderr=sys.stderr, env=env)
        except FileNotFoundError:
            print("model: the codex executable is not on PATH", file=sys.stderr)
            return 127
        return int(proc.returncode or 0)
    if cfg["harness"] == "claude-code":
        cmd = claude_argv(cfg)
        env = claude_env(cfg)
        print(f"[model] {cfg['harness']} {cfg['model']} ({cfg['id']})",
              file=sys.stderr)
        try:
            proc = subprocess.run(cmd, stdin=sys.stdin, stdout=sys.stdout,
                                  stderr=sys.stderr, env=env)
        except FileNotFoundError:
            print("model: the claude executable is not on PATH", file=sys.stderr)
            return 127
        return int(proc.returncode or 0)
    print(f"model: unknown harness {cfg['harness']!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
