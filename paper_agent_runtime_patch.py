"""Parent-tracked F003/F024/F025 fixes for the shared agent runtime.

The shared runtime lives in the ``agent-common`` git submodule. The three
verified fixes for F003 (signature/OAuth query keys were not treated as
credentials), F024 (an ``AgentSelection`` repr that printed ``prep_json``
credentials) and F025 (an unguarded ``exc.read()`` in the shared prep proxy)
were first written as uncommitted edits inside that submodule's work tree.
Review finding R07 showed that such an edit cannot be represented in the parent
commit: ``git add`` records the submodule's old HEAD, so the parent commit would
silently omit the fixes.

R07's documented alternative is to move the changes to a parent-tracked module
and leave the submodule at its recorded gitlink commit. This module is that
parent-tracked home. Importing it installs the same behaviour on the
already-imported ``agent_common.model_runtime`` module and is idempotent.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import re
from typing import Any

from agent_common import model_runtime as rt


def _install_agent_selection_repr() -> None:
    """F024: never print a credential carried in ``prep_json``.

    ``AgentSelection.api_key`` is already ``repr=False``; ``prep_json`` is not,
    so a caller that puts a key in the request defaults leaked it through the
    auto-generated repr. The replacement mirrors the class's own repr and applies
    the shared ``redact_prep_object`` mask (the helper the fix-bugs stage used).
    """
    selection = getattr(rt, "AgentSelection", None)
    if selection is None or getattr(selection, "_paper_prep_json_repr", False):
        return

    def __repr__(self) -> str:
        model = self.model
        if self.is_endpoint and model is not None:
            try:
                model = rt.redact_endpoint_url(str(model))
            except (TypeError, ValueError):
                model = "<redacted endpoint>"
        return (
            "AgentSelection(harness=%r, model=%r, legacy=%r, model_name=%r, "
            "prep_json=%r)"
            % (self.harness, model, self.legacy, self.model_name,
               rt.redact_prep_object(self.prep_json))
        )

    selection.__repr__ = __repr__
    selection._paper_prep_json_repr = True


def _install_prep_proxy_short_read_guard() -> None:
    """F025: turn a short read of a 4xx/5xx body into a clean 502.

    ``_PrepProxyHandler._forward`` reads an HTTP error body inside its
    ``except HTTPError`` branch. An ``IncompleteRead`` raised there is not caught
    by the sibling ``except`` clauses, so it escaped ``do_POST`` and the client
    saw a closed connection. ``start_prep_proxy`` reads the module-level handler
    name at call time, so replacing it with this guarded subclass covers every
    proxy started afterwards.
    """
    base = getattr(rt, "_PrepProxyHandler", None)
    if base is None or getattr(base, "_paper_short_read_guarded", False):
        return

    class _ShortReadGuardedPrepProxyHandler(base):
        _paper_short_read_guarded = True

        def do_POST(self) -> None:
            responded = False
            original_send_response = self.send_response

            def send_response(code: int, *args: Any, **kwargs: Any) -> None:
                nonlocal responded
                responded = True
                return original_send_response(code, *args, **kwargs)

            self.send_response = send_response  # type: ignore[method-assign]
            try:
                return super().do_POST()
            except http.client.HTTPException as exc:
                if responded:
                    # Headers are already on the wire; a second response would
                    # corrupt the stream. Preserve the previous failure mode.
                    raise
                raw = json.dumps(
                    {"error": {"message": (
                        "custom endpoint proxy could not read the upstream "
                        "response body: %s" % exc)}}
                ).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(raw)

        def do_GET(self) -> None:
            # The same forward path serves GET: an IncompleteRead in the error
            # body escaped do_POST-only guarding (F059).
            responded = False
            original_send_response = self.send_response

            def send_response(code: int, *args: Any, **kwargs: Any) -> None:
                nonlocal responded
                responded = True
                return original_send_response(code, *args, **kwargs)

            self.send_response = send_response  # type: ignore[method-assign]
            try:
                return super().do_GET()
            except http.client.HTTPException as exc:
                if responded:
                    raise
                raw = json.dumps(
                    {"error": {"message": (
                        "custom endpoint proxy could not read the upstream "
                        "response body: %s" % exc)}}
                ).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                with contextlib.suppress(OSError):
                    self.wfile.write(raw)

    rt._PrepProxyHandler = _ShortReadGuardedPrepProxyHandler


def _extend_credential_set(module, attribute: str, extra: frozenset) -> None:
    """Add `extra` to a module-level credential-name set, idempotently."""
    current = getattr(module, attribute, None)
    if isinstance(current, frozenset) and not extra <= current:
        setattr(module, attribute, current | extra)


def _install_credential_key_vocabulary() -> None:
    """F003/F022: treat signature/OAuth query-key spellings as credentials.

    ``_credential_key`` reads the module-level ``_CREDENTIAL_KEY_NAMES`` set by
    name at call time, so extending the module attribute here covers every
    caller (``endpoint_credentials``, ``split_endpoint_credentials`` and the
    probe/pair paths) without touching the submodule. ``recovery`` and
    ``llm_retry`` carry hand-mirrored copies of the same vocabulary; leaving
    them unextended let a diagnostic or the retry proxy print/forward the new
    secret spellings (F022).
    """
    extra = frozenset({
        "sig", "signature", "xamzsignature", "xamzcredential", "xamzsecuritytoken",
        # Google Cloud Storage signed URLs carry the same three credential
        # spellings as the AWS entries above; without them a
        # `?X-Goog-Signature=` value stayed in the base URL and reached the
        # codex argv (F42).
        "xgoogsignature", "xgoogcredential", "xgoogsecuritytoken",
        "sessiontoken", "jwt", "ticket", "code", "sas", "sastoken", "idtoken",
    })
    _extend_credential_set(rt, "_CREDENTIAL_KEY_NAMES", extra)
    # Both mirrors are read at call time, so extending them here keeps the
    # three predicates in agreement (F022).
    from agent_common import llm_retry as _llm_retry
    from agent_common import recovery as _recovery

    _extend_credential_set(_recovery, "_CREDENTIAL_KEY_NAMES", extra)
    _extend_credential_set(_llm_retry, "_CREDENTIAL_QUERY_NAMES", extra)


def _install_recovery_triple_slash_redaction() -> None:
    """F023: mask userinfo in the malformed triple-slash URL form.

    ``_redact_textual_userinfo`` accepts at most two leading slashes, so
    ``http:///user:pw@host/v1`` left the password in a durable diagnostic.
    Clients parse that form as a credential URL (RFC 3986 allows an empty
    authority). The replacement keeps the original behaviour for the forms it
    already handled and extends the prefix to any run of slashes.
    """
    from agent_common import recovery as _recovery

    if getattr(_recovery._redact_textual_userinfo,
               "_paper_triple_slash_fix", False):
        return
    # Do not shadow a submodule that already fixed the form itself.
    if "pw" not in _recovery._redact_textual_userinfo("http:///user:pw@host/v1"):
        return

    def _redact_textual_userinfo(base: str) -> str:
        match = re.match(
            r"^(?P<prefix>(?:[A-Za-z][A-Za-z0-9+.\-]*:)?/*)(?P<rest>.*)$",
            base,
        )
        if match is None:
            return base
        prefix, rest = match.group("prefix"), match.group("rest")
        authority, separator, tail = rest.partition("/")
        if "@" in authority:
            userinfo, _at, host = authority.rpartition("@")
            user, colon, _password = userinfo.partition(":")
            authority = (
                user + ":<redacted>@" + host
                if colon
                else "<redacted>@" + host
            )
        return prefix + authority + separator + tail

    _redact_textual_userinfo._paper_triple_slash_fix = True
    _recovery._redact_textual_userinfo = _redact_textual_userinfo


def _install_endpoint_fragment_credentials() -> None:
    """F079: a credential in a URL FRAGMENT must be split/rejected too.

    ``split_endpoint_credentials`` masked userinfo and credential-named query
    values but passed ``parsed.fragment`` through, and ``endpoint_credentials``
    never inspected it, so ``https://gw/v1#api_key=SECRET`` reached the adapter
    argv/patch. Treat a credential-named fragment pair like a query pair.
    """
    import urllib.parse

    if getattr(rt.split_endpoint_credentials, "_paper_fragment_fix", False):
        return

    def _fragment_secrets(fragment: str):
        if not fragment:
            return None, None
        pairs = rt._query_pairs(fragment)
        secrets = [value for key, value in pairs if rt._credential_key(key)]
        if not secrets:
            return None, None
        kept = [(key, value) for key, value in pairs
                if not rt._credential_key(key)]
        return (urllib.parse.urlencode(kept) if kept else ""), secrets[0]

    _orig_split = rt.split_endpoint_credentials
    _orig_credentials = rt.endpoint_credentials

    def split_endpoint_credentials(url):
        safe, secret = _orig_split(url)
        try:
            parsed = urllib.parse.urlsplit(safe)
        except ValueError:
            return safe, secret
        if not parsed.fragment:
            return safe, secret
        new_fragment, fragment_secret = _fragment_secrets(parsed.fragment)
        if fragment_secret is None:
            return safe, secret
        safe = urllib.parse.urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.query,
             new_fragment or "")
        )
        return safe, secret or fragment_secret

    def endpoint_credentials(url):
        found = _orig_credentials(url)
        if found:
            return found
        try:
            parsed = urllib.parse.urlsplit(str(url or ""))
        except ValueError:
            return ""
        _new, fragment_secret = _fragment_secrets(parsed.fragment)
        return "fragment parameter" if fragment_secret else ""

    split_endpoint_credentials._paper_fragment_fix = True
    rt.split_endpoint_credentials = split_endpoint_credentials
    rt.endpoint_credentials = endpoint_credentials


def install() -> None:
    """Install the parent-tracked patches; safe to call on every import."""
    _install_credential_key_vocabulary()
    _install_endpoint_fragment_credentials()
    _install_recovery_triple_slash_redaction()
    _install_agent_selection_repr()
    _install_prep_proxy_short_read_guard()


install()
