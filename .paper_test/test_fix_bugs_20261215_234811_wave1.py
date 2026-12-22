#!/usr/bin/env python3
"""Fix-bugs wave 1 regressions for run 20261215-234811.

Each check pins one re-validated candidate from verified_findings.
Run:  python3 .paper_test/test_fix_bugs_20261215_234811_wave1.py
"""
from __future__ import annotations

import http.client
import http.server
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
FAILS = []
TMPDIRS = []


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fb12152348_pp", PIPELINE)


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


def cleanup():
    for tmp in TMPDIRS:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ F01
def test_f01_lookup_snapshot_writer():
    print("\n== F01: production seed writes the lookup-verdict snapshot ==")
    tmp = scratch("fb12152348_f01_")
    src = tmp / "src"
    src.mkdir()
    (src / "main.md").write_text(
        "# Title\n\nDOI 10.1000/xyz123\n\nBody text.\n", encoding="utf-8")
    sb = tmp / "runs" / "r1_guided_review"
    ctx = SimpleNamespace(root=tmp, cfg={"placeholder_lookup": "off"},
                          state={}, reports_dir=tmp / "reports")
    pp.seed_provenance_pack(
        ctx, sb, [(src, "", pp.CORPUS_EXCLUDE_TOP)], {},
        sb / "guided_review" / "work",
        art=sb / "guided_review" / "artifacts", where="review")
    snap = tmp / "reports" / "seed_evidence" / "r1_guided_review.json"
    check("F01 snapshot file exists after provenance seeding", snap.is_file(), snap)
    data = json.loads(snap.read_text(encoding="utf-8")) if snap.is_file() else {}
    check("F01 snapshot carries the seeded lookup tables",
          isinstance(data.get("tables"), dict)
          and set(data["tables"]) >= {"IDENTIFIERS.md", "M2_references.md",
                                      "PLACEHOLDER_LOOKUP.md", "GENE_LEDGER.md"},
          data.get("tables"))


# ------------------------------------------------------------------ R01 (F01 cache hit)
def test_r01_cache_hit_lookup_snapshot():
    print("\n== R01: cache-hit review sandbox still pins seeded lookup verdicts ==")
    tmp = scratch("fb12152348_r01_")
    src = tmp / "src"
    src.mkdir()
    (src / "main.md").write_text(
        "# Title\n\nDOI 10.1000/xyz123\n\nBody text.\n", encoding="utf-8")
    root = tmp / "root"
    root.mkdir()
    ctx = SimpleNamespace(root=root, cfg={"placeholder_lookup": "off"},
                          state={}, reports_dir=root / "reports")
    snapshots = {}
    for name in ("r1_guided_review", "r1_guided_review_b"):
        sb = root / "runs" / name
        sb.mkdir(parents=True)
        pp.seed_evidence_pack(ctx, sb, src, "review")
        snapshots[name] = (
            root / "reports" / "seed_evidence" / f"{name}.json").is_file()
    check("R01 a cache-hit review sandbox gets its lookup snapshot",
          all(snapshots.values()), snapshots)
    sb2 = root / "runs" / "r1_guided_review_b"
    ident = sb2 / "guided_review" / "artifacts" / "IDENTIFIERS.md"
    text = ident.read_text(encoding="utf-8")
    check("R01 the cache-hit sandbox carries the seeded identifier row",
          "10.1000/xyz123" in text and "skipped: lookup disabled" in text,
          text[-220:])
    ident.write_text(text.replace("skipped: lookup disabled", "found: fabricated title"),
                     encoding="utf-8")
    problems = pp.lookup_evidence_problems(
        sb2, root=root, snapshot_stage="r1_guided_review_b")
    check("R01 editing a seeded verdict cell on a cache-hit sandbox is reported",
          any("orchestrator-owned verification cell was changed" in p
              for p in problems), problems)


# ------------------------------------------------------------------ F02
def test_f02_nonretryable_refusals():
    print("\n== F02: deterministic credential refusals are not retried ==")
    tmp = scratch("fb12152348_f02_")
    session = tmp / "writer"
    calls = []
    real = pp._execute_attempt_raw

    def fake(sb, rec, cmd, timeout, *args, **kwargs):
        calls.append(len(calls) + 1)
        return {"rc": 1, "dur": 0.01, "error": "MISSING_CREDENTIAL: no API key",
                "log": None}

    pp._execute_attempt_raw = fake
    error = ""
    try:
        try:
            pp._write_session(
                session,
                {"id": "x", "round": 1,
                 "write_retry_policy": {"retries": 2, "harness_retries": 6,
                                        "retry_backoff": 0, "retry_backoff_max": 0}},
                ["true"], 10, "prompt", "write-audit",
                lambda s: None, lambda s, guard: ("ok", {}))
        except ValueError as exc:
            error = str(exc)
    finally:
        pp._execute_attempt_raw = real
    check("F02 write-quality loop makes one attempt on MISSING_CREDENTIAL",
          len(calls) == 1 and "non-retryable" in error, (len(calls), error[:160]))
    p09_src = (WS / "paper_pipeline_parts" / "p09_setup.py").read_text(encoding="utf-8")
    tpl_start = p09_src.index("def _template_stage_attempts(")
    tpl_end = p09_src.index("def _ensure_template_stage_for_run(", tpl_start)
    tpl_body = p09_src[tpl_start:tpl_end]
    check("F02 template-stage loop checks the credential classifier before retrying",
          "agent_error_is_non_retryable" in tpl_body
          and tpl_body.index("agent_error_is_non_retryable")
          < tpl_body.index("retry_attempt_budget("), "template loop")
    av_start = p09_src.index("def cmd_add_venue(")
    av_body = p09_src[av_start:]
    check("F02 add-venue loop checks the credential classifier before retrying",
          "agent_error_is_non_retryable" in av_body
          and av_body.index("agent_error_is_non_retryable")
          < av_body.index("retry_attempt_budget("), "add-venue loop")


# ------------------------------------------------------------------ F03
def test_f03_fixed_venue_profile_object():
    print("\n== F03: pending-profile setup passes the fixed venue object correctly ==")
    tmp = scratch("fb12152348_f03_")
    captured = {}
    real = pp._execute_attempt_in

    def fake(sb, rec, cmd, timeout, **kwargs):
        prompt = Path(sb) / kwargs.get("prompt_name", "PROMPT.md")
        captured["prompt"] = prompt.read_text(encoding="utf-8") if prompt.is_file() else ""
        return {"rc": 1, "dur": 0.01, "error": "stub failure", "log": None}

    pp._execute_attempt_in = fake
    try:
        result = pp.infer_venue_selection(
            tmp, ["true"], timeout=1, fixed_venue=pp.generic_venue_profile(),
            want_documents=False)
    finally:
        pp._execute_attempt_in = real
    prompt = captured.get("prompt", "")
    check("F03 fixed venue is honored instead of silently dropped",
          "The venue is ALREADY decided: `generic`" in prompt and not result.get("ok"),
          (result.get("error"), prompt[:120]))


# ------------------------------------------------------------------ F04
def test_f04_unicode_round_ordinals():
    print("\n== F04: Unicode digit round tokens are usage errors, not tracebacks ==")
    codes = []
    for token in ("²", "①"):
        code = None
        err = io.StringIO()
        old_err = sys.stderr
        sys.stderr = err
        try:
            try:
                pp.parse_only_rounds(token, token)
            except SystemExit as exc:
                code = exc.code
        finally:
            sys.stderr = old_err
        codes.append((token, code, err.getvalue()[-120:]))
    check("F04 U+00B2 and U+2460 exit with usage code 2",
          all(code == 2 for _t, code, _m in codes), codes)
    check("F04 normal ordinals still parse",
          pp.parse_only_rounds("1-3,5", "1-3,5") == {1, 2, 3, 5})


# ------------------------------------------------------------------ F06
def test_f06_missing_lookup_columns():
    print("\n== F06: renamed/missing verdict columns cannot bypass the gate ==")
    tmp = scratch("fb12152348_f06_")
    sb = tmp / "runs" / "r1_guided_review"
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True)
    snap = tmp / "reports" / "seed_evidence" / "r1_guided_review.json"
    snap.parent.mkdir(parents=True)
    snap.write_text(json.dumps({"version": 1, "tables": {
        "IDENTIFIERS.md": ["not checked"]}}), encoding="utf-8")
    (art / "IDENTIFIERS.md").write_text(
        "| # | document | kind | value | verified | context | disposition |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | D | doi | 10.1/a | not checked | ctx | OK |\n",
        encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb, root=tmp)
    check("F06 renamed verification header is reported",
          any("missing its 'verification' column" in p for p in problems), problems)
    (art / "IDENTIFIERS.md").write_text(
        "| # | document | kind | value | verification | context | note |\n"
        "|---|---|---|---|---|---|---|\n"
        "| 1 | D | doi | 10.1/a | not checked | ctx | OK |\n",
        encoding="utf-8")
    problems2 = pp.lookup_evidence_problems(sb, root=tmp)
    check("F06 removed disposition column is reported",
          any("missing its disposition/resolution column" in p for p in problems2),
          problems2)


# ------------------------------------------------------------------ F08
def test_f08_split_repeated_header_blocks():
    print("\n== F08: repeated-header blocks are aggregated for the verdict pin ==")
    tmp = scratch("fb12152348_f08_")
    sb = tmp / "runs" / "r1_guided_review"
    art = sb / "guided_review" / "artifacts"
    art.mkdir(parents=True)
    snap = tmp / "reports" / "seed_evidence" / "r1_guided_review.json"
    snap.parent.mkdir(parents=True)
    snap.write_text(json.dumps({"version": 1, "tables": {
        "IDENTIFIERS.md": ["not checked", "not checked"]}}), encoding="utf-8")
    header = ("| # | document | kind | value | verification | context | disposition |\n"
              "|---|---|---|---|---|---|---|\n")
    (art / "IDENTIFIERS.md").write_text(
        header + "| 1 | D | doi | 10.1/a | not checked | ctx | |\n\n"
        + header + "| 2 | D | doi | 10.1/b | not checked | ctx | |\n",
        encoding="utf-8")
    problems = pp.lookup_evidence_problems(sb, root=tmp)
    check("F08 a split seeded table is not reported as a deleted row",
          problems == [], problems)


# ------------------------------------------------------------------ F09
def test_f09_revision_token_parity():
    print("\n== F09: standalone and pipeline token scope agree on submitted docs ==")
    tmp = scratch("fb12152348_f09_")
    pkg = tmp / "pkg"
    (pkg / "submission").mkdir(parents=True)
    (pkg / "submission" / "main.md").write_text("Main body.\n", encoding="utf-8")
    (pkg / "other.md").write_text("Other body.\n", encoding="utf-8")
    token = pp.revision_token_for_dir(pkg)["token"]
    (pkg / "submission" / "main.md").rename(
        pkg / "submission" / f"main-{token}.md")
    (pkg / "other.md").rename(pkg / "other-0xdeadbeefcafe.md")
    pipe = pp.revision_token_for_dir(pkg)
    proc = subprocess.run(
        [sys.executable, str(WS / "paper-skills" / "paper-revise" / "scripts" /
                             "revision_token.py"), str(pkg), "--json"],
        capture_output=True, text=True, timeout=60)
    standalone = {}
    try:
        standalone = json.loads(proc.stdout)
    except ValueError:
        pass
    check("F09 pipeline reports the submitted-only token as consistent",
          pipe.get("consistent") is True, pipe)
    check("F09 standalone matches the pipeline's submitted-only scope",
          proc.returncode == 0 and standalone.get("consistent") is True
          and standalone.get("doc_hex_tokens") == pipe.get("doc_hex_tokens"),
          (proc.returncode, standalone.get("doc_hex_tokens"),
           pipe.get("doc_hex_tokens"), proc.stderr[:160]))


# ------------------------------------------------------------------ F10/F11
def test_f10_f11_author_markers():
    print("\n== F10/F11: non-Latin tokens match; ordinary prose does not ==")
    tmp = scratch("fb12152348_f10_")
    toks = pp.normalize_author_tokens(["作者待补"])
    check("F10 non-Latin author token folds to a non-empty key",
          toks == ["作者待补"] and bool(pp.author_token_key("作者待补")),
          (toks, pp.author_token_key("作者待补")))
    (tmp / "main.md").write_text("作者待补 here\n", encoding="utf-8")
    check("F10 configured non-Latin marker is scanned",
          pp.scan_placeholders_in_sources([(tmp, "", ())], author_tokens=toks)
          ["count"] == 1)
    prose = scratch("fb12152348_f11_")
    (prose / "main.md").write_text(
        "Each author to complete the form before submission.\n", encoding="utf-8")
    check("F11 ordinary prose 'author to complete' is not a placeholder",
          pp.scan_placeholders_in_sources([(prose, "", ())])["count"] == 0)
    marker = scratch("fb12152348_f11m_")
    (marker / "main.md").write_text("[AUTHOR TO COMPLETE: state n]\n", encoding="utf-8")
    check("F11 bracketed canonical marker is still counted",
          pp.scan_placeholders_in_sources([(marker, "", ())])["count"] == 1)
    custom = scratch("fb12152348_f11c_")
    (custom / "main.md").write_text("TODO_AUTHOR: fill\n", encoding="utf-8")
    check("F11 custom configured token keeps its boundary match",
          pp.scan_placeholders_in_sources(
              [(custom, "", ())], author_tokens=["TODO_AUTHOR"])["count"] == 1)


# ------------------------------------------------------------------ F12/F13/F14/F41
def test_f12_f13_f14_f41_proxy_parity():
    print("\n== F12/F13/F14/F41: model adapter reuses the shared prep proxy ==")
    m = _load("fb12152348_model_agent", WS / "paper_model_agent.py")
    rt = m.rt
    try:
        import agent_common.proxy as proxy_mod
    except ImportError:
        sys.path.insert(0, str(WS / "agent-common"))
        import agent_common.proxy as proxy_mod
    check("F41 model adapter uses the shared prep proxy handler",
          m._PrepProxyHandler is rt._PrepProxyHandler,
          (m._PrepProxyHandler, rt._PrepProxyHandler))
    h = object.__new__(m._PrepProxyHandler)
    h.path = "/v1/chat/completions?api_key=SECRET&x=1"
    h.server = SimpleNamespace(target_base="https://api.example", target_query="")
    got = None
    try:
        h._target()
    except ValueError as exc:
        got = str(exc)
    check("F12 credential-bearing query is rejected by the model adapter proxy",
          got is not None and "credential" in got.lower(), got)

    class Quiet(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *args):
            pass

    class TruncUpstream(Quiet):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"hello")

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TruncUpstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        proxy, err = m.start_prep_proxy(
            f"http://127.0.0.1:{srv.server_address[1]}/v1", {"temperature": 0.1})
        check("F13 proxy starts for truncation check", bool(proxy) and not err, err)
        truncated = False
        if proxy:
            u = urllib.parse.urlsplit(proxy)
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            conn.request("POST", "/v1/chat/completions",
                         body=json.dumps({"model": "m", "messages": []}),
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            try:
                resp.read()
            except http.client.IncompleteRead:
                truncated = True
            finally:
                conn.close()
        check("F13 truncated success body raises IncompleteRead on the client",
              truncated, truncated)
    finally:
        m.stop_prep_proxy()
        srv.shutdown()
        srv.server_close()

    class BigErrorUpstream(Quiet):
        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n:
                self.rfile.read(n)
            raw = b"E" * 2048
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    old_cap = getattr(proxy_mod, "_ERROR_BODY_MAX_BYTES", None)
    proxy_mod._ERROR_BODY_MAX_BYTES = 128
    srv2 = http.server.ThreadingHTTPServer(("127.0.0.1", 0), BigErrorUpstream)
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    try:
        proxy2, err2 = m.start_prep_proxy(
            f"http://127.0.0.1:{srv2.server_address[1]}/v1", {"temperature": 0.1})
        status = 0
        if proxy2:
            u = urllib.parse.urlsplit(proxy2)
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
            conn.request("POST", "/v1/chat/completions",
                         body=json.dumps({"model": "m", "messages": []}),
                         headers={"Content-Type": "application/json"})
            resp = conn.getresponse()
            status = resp.status
            resp.read()
            conn.close()
        check("F14 oversized upstream error body is refused with a typed 502",
              status == 502, (status, err2))
    finally:
        if old_cap is not None:
            proxy_mod._ERROR_BODY_MAX_BYTES = old_cap
        m.stop_prep_proxy()
        srv2.shutdown()
        srv2.server_close()


# ------------------------------------------------------------------ F16/F17
def test_f16_f17_downloader():
    print("\n== F16/F17: HTTPS-only downloader refuses redirects and bad lengths ==")
    try:
        opener = pp._official_opener()
        handlers = [h for h in opener.handlers
                    if isinstance(h, urllib.request.HTTPRedirectHandler)]
        check("F16 official downloader uses a redirect-refusing handler",
              bool(handlers) and all(
                  h.redirect_request(None, None, 302, None, {},
                                     "http://evil.invalid/x") is None
                  for h in handlers), [type(h).__name__ for h in handlers])
    except Exception as exc:
        check("F16 official downloader uses a redirect-refusing handler",
              False, f"{type(exc).__name__}: {exc}")

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("templates/a.tex", "\\documentclass{article}\n")
    zdata = zbuf.getvalue()

    class FakeResp:
        def __init__(self, headers):
            self.status = 200
            self.headers = headers
            self._pos = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, n=-1):
            if n is None or n < 0:
                n = len(zdata) - self._pos
            chunk = zdata[self._pos:self._pos + n]
            self._pos += len(chunk)
            return chunk

    class FakeOpener:
        def __init__(self, headers):
            self.headers = headers

        def open(self, req, timeout=None):
            return FakeResp(self.headers)

    old_opener = pp._official_opener
    values = []
    try:
        pp._official_opener = lambda: FakeOpener({"Content-Length": "²"})
        values.append(pp._official_download("https://example.invalid/x.zip", 5,
                                            allow_network=True))
        pp._official_opener = lambda: FakeOpener({"Content-Length": "9" * 5000})
        giant_error = ""
        try:
            pp._official_download("https://example.invalid/x.zip", 5,
                                  allow_network=True)
        except Exception as exc:
            giant_error = f"{type(exc).__name__}: {exc}"
    finally:
        pp._official_opener = old_opener
    check("F17 Unicode Content-Length does not crash the download",
          bool(values) and values[0] == zdata)
    check("F17 overlong Content-Length is a clean size error",
          "too large" in giant_error, giant_error[:120])


# ------------------------------------------------------------------ F18
def test_f18_relative_root_digest():
    print("\n== F18: relative --root still refreshes the venue digest ==")
    tmp = scratch("fb12152348_f18_")
    root = tmp / "relroot"
    (root / "venue_profiles").mkdir(parents=True)
    src = WS / "venue_profiles" / "generic.json"
    if src.is_file():
        shutil.copy2(src, root / "venue_profiles" / "generic.json")
    else:
        (root / "venue_profiles" / "generic.json").write_text("{}", encoding="utf-8")
    calls = []
    real_refresh = pp._refresh_venue_module_digest
    pp._refresh_venue_module_digest = lambda r, d: calls.append((str(r), str(d))) or True
    old_cwd = os.getcwd()
    old_argv = list(sys.argv)
    try:
        os.chdir(tmp)
        sys.argv = [sys.argv[0], "--root", "relroot"]
        args = SimpleNamespace(venue="generic", root="relroot", profiles_dir=None,
                               refresh=False, timeout=1, no_cache=True,
                               offline=True)
        try:
            pp.cmd_fetch_venue_templates(args)
        except SystemExit:
            pass
    finally:
        os.chdir(old_cwd)
        sys.argv = old_argv
        pp._refresh_venue_module_digest = real_refresh
    check("F18 relative --root still calls the digest refresh",
          any(r == "relroot" for r, _d in calls), calls)


# ------------------------------------------------------------------ F19
def test_f19_setup_no_template_url_warning():
    print("\n== F19: setup warns when the profile declares no template URL ==")
    tmp = scratch("fb12152348_f19_")
    src = tmp / "src"
    src.mkdir()
    (src / "main.md").write_text("# Title\n\nBody.\n", encoding="utf-8")
    root = tmp / "root"
    env = dict(os.environ, PAPER_TEMPLATE_AUTOFETCH="0")
    proc = subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(root), "--venue", "generic", "--fetch-templates",
         "--rounds", "1", "--rewrites", "1", "--revises", "0", "--judges", "1",
         "--integrators", "0x0", "--placeholder-lookup", "off"],
        capture_output=True, text=True, timeout=300, env=env)
    check("F19 setup warns that the profile declares no template URL",
          proc.returncode == 0
          and "the profile declares no" in proc.stdout
          and "sources.word_templates/latex_templates URL" in proc.stdout,
          (proc.returncode, proc.stdout[-400:], proc.stderr[-200:]))


# ------------------------------------------------------------------ F20
def test_f20_decision_artifact_matcher():
    print("\n== F20: only strict 12-hex tokenized corpus artifacts are archived ==")
    ctx = SimpleNamespace(root=Path("/tmp/example/root"))
    got = {n: pp.decision_artifact_name_matches(ctx, n) for n in (
        "corpus_root", "corpus_root.zip", "corpus_root-0x0123456789ab",
        "corpus_root-0x0123456789ab.zip", "corpus_root-0xnotes.txt",
        "corpus_root-0x0123456789ABCD.zip", "submission_root-0x0123456789ab.zip",
        "final-clean-version_root-0x0123456789ab.zip")}
    check("F20 unrelated -0x operator name is not matched",
          got["corpus_root-0xnotes.txt"] is False
          and got["corpus_root-0x0123456789ABCD.zip"] is False, got)
    check("F20 valid legacy/tokenized artifacts are still matched",
          all(got[n] for n in ("corpus_root", "corpus_root.zip",
                               "corpus_root-0x0123456789ab",
                               "corpus_root-0x0123456789ab.zip",
                               "submission_root-0x0123456789ab.zip",
                               "final-clean-version_root-0x0123456789ab.zip")),
          got)


# ------------------------------------------------------------------ F21
def test_f21_m24_glossary_gap_pins():
    print("\n== F21: unreadable corpus gaps mark M24/GLOSSARY pins UNKNOWN ==")
    base = scratch("fb12152348_f21_")
    (base / "main.md").write_text(
        "# Title\n\nThe samples were analysed with assayX and assayY.\n",
        encoding="utf-8")
    (base / "bad.docx").write_bytes(b"not a zip file")
    ctx = SimpleNamespace(root=base, cfg={"placeholder_lookup": "off",
                                          "venue": "generic"},
                          state={}, reports_dir=base / "reports")
    pins = pp.review_seeded_row_pins(ctx, base)
    m24 = pins.get("artifacts/M24_concepts.md") or []
    gloss = pins.get("artifacts/GLOSSARY.md") or []
    check("F21 M24 pin records an UNKNOWN error on corpus gaps",
          bool(m24) and any(p.get("error") for p in m24), m24)
    check("F21 GLOSSARY pin records an UNKNOWN error on corpus gaps",
          bool(gloss) and any(p.get("error") for p in gloss), gloss)


# ------------------------------------------------------------------ F27/F28/F29/F31
def test_f27_f28_f29_f31_skill_scripts():
    print("\n== F27/F28/F29/F31: review-skill scripts stay bounded ==")
    scripts = WS / "paper-skills" / "paper-review" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    ec = _load("fb12152348_citations", scripts / "extract_citations.py")
    eo = _load("fb12152348_occurrences", scripts / "extract_occurrences.py")
    en = _load("fb12152348_numbers", scripts / "extract_numbers.py")
    cc = _load("fb12152348_convert", scripts / "convert_corpus.py")
    got = None
    try:
        got = ec.parse_nums("1-" + "9" * 5000)
    except Exception as exc:
        got = f"{type(exc).__name__}: {exc}"
    check("F27 long digit range does not crash parse_nums",
          isinstance(got, list), str(got)[:100])
    got2 = None
    try:
        pat = eo.variant_pattern("9" * 5000, "value")
        got2 = bool(pat.search("x"))
    except Exception as exc:
        got2 = f"{type(exc).__name__}: {exc}"
    check("F28 long integer term does not crash variant_pattern",
          got2 in (True, False), str(got2)[:100])
    got3 = None
    try:
        got3 = en._metric_key("p-value", "5 x 10^9999999999")
    except Exception as exc:
        got3 = f"{type(exc).__name__}: {exc}"
    check("F29 huge exponent is rejected without giant exponentiation",
          got3 == "5 x 10^9999999999", str(got3)[:100])
    tmp = scratch("fb12152348_f31_")
    rtf = tmp / "big.rtf"
    rtf.write_bytes(b"{\\rtf1 " + b"x" * 200 + b"}")
    old_budget = cc.MAX_PLAIN_BYTES
    cc.MAX_PLAIN_BYTES = 16
    try:
        text, notes = cc.rtf_to_text(str(rtf))
    finally:
        cc.MAX_PLAIN_BYTES = old_budget
    check("F31 over-budget RTF is refused before reading",
          text == "" and any("over the" in n and "budget" in n for n in notes),
          (text[:40], notes))


# ------------------------------------------------------------------ F34
def test_f34_submission_string():
    print("\n== F34: string 'false' in documents[].submission is not truthy ==")
    mapping, problems = pp.validate_document_items([
        {"path": "a.docx", "role": "main_manuscript", "submission": "false"}])
    check("F34 string 'false' becomes submission=False",
          not problems and mapping.get("a.docx", (None, None))[1] is False,
          (mapping, problems))
    mapping2, problems2 = pp.validate_document_items([
        {"path": "a.docx", "role": "main_manuscript", "submission": "maybe"}])
    check("F34 malformed submission value is a validation problem",
          bool(problems2) and not mapping2, (mapping2, problems2))


# ------------------------------------------------------------------ F36
def test_f36_cached_lookup_survives_probe_failure():
    print("\n== F36: a fresh cached lookup verdict does not need the network probe ==")
    tmp = scratch("fb12152348_f36_")
    (tmp / "reports").mkdir(parents=True)
    stamp = pp.utcnow()
    (tmp / "reports" / "LOOKUP_CACHE.json").write_text(json.dumps({
        "doi|10.1/a": {"verdict": "found", "hits": [{"title": "T"}],
                       "errors": [], "checked_at": stamp}}), encoding="utf-8")
    ctx = SimpleNamespace(root=tmp, cfg={"placeholder_lookup": "online"}, state={})
    real_probe = pp.lookup_network_available
    pp.lookup_network_available = lambda kind=None, timeout=None: False
    try:
        rows = pp._lookup_batch(ctx, [{"kind": "doi", "query": "10.1/a"}], "test")
    finally:
        pp.lookup_network_available = real_probe
    check("F36 cached found verdict is returned as found, not skipped",
          bool(rows) and rows[0].get("verdict") == "found"
          and rows[0].get("cached") is True, rows[:1])


def main():
    tests = [
        test_f01_lookup_snapshot_writer,
        test_r01_cache_hit_lookup_snapshot,
        test_f02_nonretryable_refusals,
        test_f03_fixed_venue_profile_object,
        test_f04_unicode_round_ordinals,
        test_f06_missing_lookup_columns,
        test_f08_split_repeated_header_blocks,
        test_f09_revision_token_parity,
        test_f10_f11_author_markers,
        test_f12_f13_f14_f41_proxy_parity,
        test_f16_f17_downloader,
        test_f18_relative_root_digest,
        test_f19_setup_no_template_url_warning,
        test_f20_decision_artifact_matcher,
        test_f21_m24_glossary_gap_pins,
        test_f27_f28_f29_f31_skill_scripts,
        test_f34_submission_string,
        test_f36_cached_lookup_survives_probe_failure,
    ]
    only = sys.argv[1:] if len(sys.argv) > 1 else None
    try:
        for fn in tests:
            if only and not any(name in fn.__name__ for name in only):
                continue
            fn()
    finally:
        cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} failure(s): {', '.join(FAILS)}")
        return 1
    print("0 failure(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
