#!/usr/bin/env python3
"""Regression checks for the 2026-11-30 fix-bugs wave 2.

Run:  conda run -n paper-refine-test python \
          .paper_test/test_fix_bugs_20261130_wave2.py

Pins the three candidates wave 1 confirmed but deferred:
  * F01  a judge view must not reference a file it omitted;
  * F34  pytest collection must not import/execute the script-style suites;
  * F62  an unsanitizable container must not be copied into a judge view.
Each check uses tempfile.mkdtemp() (honours TMPDIR).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
_spec = importlib.util.spec_from_file_location("paper_wave2", str(WS / "paper_refine_pipeline.py"))
pp = importlib.util.module_from_spec(_spec)
sys.modules["paper_wave2"] = pp
_spec.loader.exec_module(pp)

FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def png_1x1() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def make_view(prefix: str, files: dict) -> tuple:
    """Build one judge view over `files` (rel path -> str|bytes) under non-revised."""
    tmp = scratch(prefix)
    root = tmp / "root"
    (root / "runs").mkdir(parents=True)
    for rel, data in files.items():
        p = root / "non-revised" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8")
    ctx = pp.Ctx(root)
    ctx.cfg = {"rounds": 1, "judges": 1, "rewrites": [0], "revises": [1], "source": ""}
    ctx.state = {"version": pp.STATE_VERSION, "runs": {}, "rounds": {}, "pinned": [],
                 "log": [], "source_manifest": pp.hash_manifest(root / "non-revised"),
                 "original_digest": pp.corpus_tree_digest(root / "non-revised")}
    rec = ctx.register("r1_a1", "a1", 1, "runs/r1_a1")
    pp.copy_into(ctx.pristine, ctx.sandbox_of(rec) / "base")
    ctx.sandbox_of(rec).mkdir(parents=True, exist_ok=True)
    dst = tmp / "view"
    pp.build_judge_view(ctx, 1, "a1", dst, time.time(), "wave2-seed")
    return ctx, dst


def gaps(ctx) -> list:
    return [g for value in (ctx.state.get("view_transform_warnings") or {}).values()
            for g in value]


def test_f01_omitted_reference_is_neutralized():
    print("\n== F01: a view never references a file it omitted ==")
    tex = ("\\documentclass{article}\n\\begin{document}\n"
           "\\includegraphics{raw-data/bad.png}\n"
           "\\includegraphics{raw-data/good.png}\n"
           "\\end{document}\n")
    ctx, dst = make_view("fbw2_f01_", {
        "manuscript.tex": tex,
        "raw-data/bad.png": b"\x89PNG-fake",
        "raw-data/good.png": png_1x1(),
    })
    view_tex = next(dst.rglob("*.tex")).read_text(encoding="utf-8")
    refs = re.findall(r"\\includegraphics\{([^}]*)\}", view_tex)
    check("F01 the unsanitizable image is omitted",
          not any(p.name.endswith(".png") and b"\x89PNG-fake" in p.read_bytes()
                  for p in dst.rglob("*") if p.is_file()), refs)
    check("F01 no rewritten reference names the omitted image",
          not any("bad" in ref for ref in refs), refs)
    check("F01 every remaining rewritten reference resolves in the view",
          bool(refs) and all((dst / ref).is_file() for ref in refs), refs)
    check("F01 the sanitizable figure is still referenced",
          any(ref.startswith("evidence/raw-data/") and ref.endswith(".png")
              for ref in refs), refs)
    check("F01 the omission is a named gap",
          any("bad.png" in g and "omitted" in g for g in gaps(ctx)), gaps(ctx))
    check("F01 expected digest matches the built view",
          pp.judge_view_digest(dst) == pp.expected_view_digest(ctx, 1, "a1", "wave2-seed"))


def test_f62_unknown_container_is_omitted():
    print("\n== F62: an unsanitizable container never reaches the panel ==")
    payload = b"PK\x03\x04ODF-ish<dc:creator>Jane Doe</dc:creator>\x00\x01"
    ctx, dst = make_view("fbw2_f62_", {
        "manuscript.md": "# Title\n\nBody.\n",
        "supplement.odt": payload,
    })
    files = [p for p in dst.rglob("*") if p.is_file()]
    check("F62 the container is not in the view", not any(p.suffix == ".odt" for p in files),
          [p.name for p in files])
    check("F62 its metadata bytes do not survive anywhere in the view",
          not any(payload in p.read_bytes() for p in files), [p.name for p in files])
    check("F62 the omission is a named gap",
          any("supplement.odt" in g and "omitted" in g for g in gaps(ctx)), gaps(ctx))
    check("F62 expected digest matches the built view",
          pp.judge_view_digest(dst) == pp.expected_view_digest(ctx, 1, "a1", "wave2-seed"))


def test_f34_pytest_collection_does_not_execute_scripts():
    print("\n== F34: pytest collection does not import the script suites ==")
    try:
        import pytest  # noqa: F401
        installed = True
    except Exception:
        installed = False
    if not installed:
        print("[skip] F34 pytest is not installed in this interpreter")
        return
    target = WS / ".paper_test" / "test_artifact_repair.py"
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q", str(target)],
            cwd=str(WS), capture_output=True, text=True, timeout=60)
        timed_out = False
    except subprocess.TimeoutExpired:
        proc, timed_out = None, True
    output = "" if proc is None else (proc.stdout + proc.stderr)
    check("F34 a direct collection of a script suite terminates", not timed_out,
          "timed out after 60s" if timed_out else "")
    if proc is not None:
        check("F34 it imports no test item (no hang, no stage run)",
              "no tests collected" in output, output.strip()[-200:])
    try:
        proc_dir = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q",
             str(WS / ".paper_test")],
            cwd=str(WS), capture_output=True, text=True, timeout=180)
        dir_out = proc_dir.stdout + proc_dir.stderr
        check("F34 the directory collection still finds the two pytest suites",
              proc_dir.returncode == 0
              and "test_layout_integrity_2026_1019.py" in dir_out
              and "test_debug_2026_1019b.py" in dir_out,
              dir_out.strip()[-300:])
    except subprocess.TimeoutExpired:
        check("F34 the directory collection terminates", False, "timed out after 180s")


def test_c87_large_mcp_reply_is_not_a_flood():
    print("\n== C87/F80: a large valid reply and a flood are told apart ==")
    srv = scratch("fbw2_c87_") / "server.py"
    srv.write_text(
        "import json, sys\n"
        "for line in sys.stdin:\n"
        "    try:\n"
        "        msg = json.loads(line)\n"
        "    except ValueError:\n"
        "        continue\n"
        "    rid = msg.get('id')\n"
        "    if rid == 1:\n"
        "        out = {'jsonrpc': '2.0', 'id': 1, 'result': {}}\n"
        "    elif rid == 2:\n"
        "        out = {'jsonrpc': '2.0', 'id': 2, 'result': {'content': [\n"
        "            {'type': 'text', 'text': 'x' * 1200000}]}}\n"
        "    else:\n"
        "        continue\n"
        "    sys.stdout.write(json.dumps(out) + '\\n')\n"
        "    sys.stdout.flush()\n"
        "    if rid == 2:\n"
        "        break\n", encoding="utf-8")
    rep = pp.mcp_stdio_tool_call(
        {"command": sys.executable, "args": [str(srv)]},
        "tools/call", {}, timeout=10)
    content = (rep.get("result") or {}).get("content") or [{}]
    text = content[0].get("text") or ""
    check("C87 a 1.2 MB JSON-RPC reply is accepted, not reported as a flood",
          rep.get("ok") is True and len(text) == 1200000,
          f"ok={rep.get('ok')} err={rep.get('error')} len={len(text)}")


def main() -> int:
    test_f01_omitted_reference_is_neutralized()
    test_f62_unknown_container_is_omitted()
    test_c87_large_mcp_reply_is_not_a_flood()
    test_f34_pytest_collection_does_not_execute_scripts()
    print()
    if FAILS:
        print(f"{len(FAILS)} CHECK(S) FAILED: {', '.join(FAILS)}")
        return 1
    print("ALL FIX-BUGS WAVE-2 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
