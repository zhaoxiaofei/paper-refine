#!/usr/bin/env python3
"""Regression checks for the E14 dynamic-XFA PDF edit exception."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
TMPDIRS = []
FAILS = []
XFA_EDIT = WS / "paper-skills" / "paper-revise" / "scripts" / "xfa_edit.py"


def scratch(prefix: str) -> Path:
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


XE = load("xfa_edit_e14", XFA_EDIT)


def run_cli(*args, input_text=None, timeout=None):
    return subprocess.run(
        [sys.executable, str(XFA_EDIT), *map(str, args)],
        cwd=WS, text=True, capture_output=True, input=input_text,
        timeout=timeout,
    )


def _stream(data: bytes, extra: bytes = b"") -> bytes:
    compressed = zlib.compress(data, 9)
    return (b"<< /Length " + str(len(compressed)).encode()
            + b" /Filter /FlateDecode" + extra + b" >>\nstream\n"
            + compressed + b"\nendstream")


def _datasets(author: str = "A&#xD;B", lastupdate: str = "2026-01-01") -> bytes:
    return (
        '<xfa:datasets xmlns:xfa="http://www.xfa.org/schema/xfa-data/1.0/">'
        '<xfa:data><form><Maincontent><Header>'
        f'<author>{author}</author><lastupdate>{lastupdate}</lastupdate>'
        '</Header><Humans>'
        '<humandetails>one</humandetails><humandetails>two</humandetails>'
        '<humandetails>three</humandetails></Humans>'
        '</Maincontent></form></xfa:data></xfa:datasets>'
    ).encode("utf-8")


def _plain_pdf(path: Path, *, xref: bool = False, xdp: bool = False,
               acroform: bool = False) -> None:
    catalog = b"<< /Type /Catalog /Pages 2 0 R"
    if xdp or acroform:
        catalog += b" /AcroForm 4 0 R"
    objects = {
        1: catalog + b" >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    }
    if xdp:
        objects[4] = b"<< /Fields [] /XFA 5 0 R >>"
        objects[5] = _stream(b"<xdp:xdp><datasets/></xdp:xdp>")
    else:
        objects[4] = b"<< /Fields [] >>"
        objects[5] = _stream(_datasets())
    _write_pdf(path, objects, xref=xref)


def _xfa_pdf(path: Path, *, xref: bool = False, header: bytes = b"%PDF-1.7") -> None:
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
        4: (b"<< /Fields [] /XFA [(config) 5 0 R (datasets) 6 0 R "
            b"(form) 7 0 R] >>"),
        5: _stream(b"<xfa:config/>"),
        6: _stream(_datasets(), b" /DL 999"),
        7: _stream(b"<form/>"),
        8: _stream(_datasets(lastupdate="1999-01-01")),
    }
    _write_pdf(path, objects, xref=xref, header=header)


def _write_pdf(path: Path, objects: dict, *, xref: bool = False,
               header: bytes = b"%PDF-1.7") -> None:
    if not xref:
        out = bytearray(header + b"\n")
        offsets = {}
        for num in sorted(objects):
            offsets[num] = len(out)
            out += f"{num} 0 obj\n".encode() + objects[num] + b"\nendobj\n"
        xref_at = len(out)
        size = max(objects) + 1
        out += f"xref\n0 {size}\n".encode()
        out += b"0000000000 65535 f \n"
        for num in range(1, size):
            if num in offsets:
                out += f"{offsets[num]:010d} 00000 n \n".encode()
            else:
                out += b"0000000000 00000 f \n"
        out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n".encode()
        out += f"{xref_at}\n%%EOF\n".encode()
        path.write_bytes(out)
        return

    # Put the catalog and page tree into an object stream, then write an xref
    # stream -- the shape the real LiveCycle form uses.
    embedded = [1, 2, 3, 4]
    body = bytearray()
    pairs = []
    for num in embedded:
        pairs.append((num, len(body)))
        body += objects[num] + b" "
    first = len(" ".join(f"{num} {off}" for num, off in pairs)) + 1
    objstm = " ".join(f"{num} {off}" for num, off in pairs).encode() + b" "
    objstm += bytes(body)
    objstm_num = max(objects) + 1
    xref_num = objstm_num + 1
    out = bytearray(header + b"\n")
    offsets = {}
    for num in sorted(objects):
        if num in embedded:
            continue
        offsets[num] = len(out)
        out += f"{num} 0 obj\n".encode() + objects[num] + b"\nendobj\n"
    offsets[objstm_num] = len(out)
    out += f"{objstm_num} 0 obj\n".encode()
    out += _stream(objstm, b" /Type /ObjStm /N 4 /First " + str(first).encode())
    out += b"\nendobj\n"
    xref_at = len(out)
    size = xref_num + 1
    width = 3 if xref_at < (1 << 24) else 4
    rowlen = 1 + width + 2
    rows = bytearray()
    rows += bytes([0]) + (0).to_bytes(width, "big") + (65535).to_bytes(2, "big")
    for num in range(1, size):
        if num in embedded:
            rows += bytes([2]) + objstm_num.to_bytes(width, "big")
            rows += embedded.index(num).to_bytes(2, "big")
        elif num in offsets:
            rows += bytes([1]) + offsets[num].to_bytes(width, "big")
            rows += (0).to_bytes(2, "big")
        elif num == xref_num:
            rows += bytes([1]) + xref_at.to_bytes(width, "big") + (0).to_bytes(2, "big")
        else:
            rows += bytes([0]) + (0).to_bytes(width, "big") + (0).to_bytes(2, "big")
    compressed = zlib.compress(bytes(rows), 9)
    xref_obj = (
        f"<< /Type /XRef /Size {size} /Root 1 0 R /W [1 {width} 2] "
        f"/Index [0 {size}] /Filter /FlateDecode /Length {len(compressed)} >>\n"
        "stream\n"
    ).encode() + compressed + b"\nendstream"
    out += f"{xref_num} 0 obj\n".encode() + xref_obj + b"\nendobj\n"
    out += f"startxref\n{xref_at}\n%%EOF\n".encode()
    path.write_bytes(out)


def _read_xfa(path: Path, cls):
    doc = cls(path.read_bytes())
    packets, refs = doc.xfa_packets()
    return doc, packets, refs


def test_rejects_non_xfa_and_xdp():
    print("\n== E14 refuses every non-dynamic-XFA PDF ==")
    tmp = scratch("xfa_e14_refuse_")
    for name, xref, xdp, acroform in (
            ("plain.pdf", False, False, False),
            ("acropdf.pdf", True, False, True),
            ("xdp.pdf", False, True, False)):
        pdf = tmp / name
        _plain_pdf(pdf, xref=xref, xdp=xdp, acroform=acroform)
        result = run_cli("list", pdf)
        check(f"{name} is refused by the XFA helper", result.returncode == 2,
              result.stderr.strip())
        out = tmp / (name + ".out.pdf")
        result = run_cli("set", pdf, out, "--lastupdate", "2099-01-01")
        check(f"{name} is refused by set and yields no output",
              result.returncode == 2 and not out.exists(), result.stderr.strip())
    check("refusal says the form is not editable XFA",
          "AcroForm" in run_cli("list", tmp / "plain.pdf").stderr
          or "XFA" in run_cli("list", tmp / "plain.pdf").stderr)


def test_rejects_unsafe_reads():
    print("\n== E14 reads regular files only, under bounded IO ==")
    tmp = scratch("xfa_e14_reads_")
    source = tmp / "form.pdf"
    _xfa_pdf(source)
    link = tmp / "form-link.pdf"
    link.symlink_to(source)
    result = run_cli("list", link)
    check("a symlinked XFA is refused", result.returncode == 2
          and "symlink" in result.stderr, result.stderr.strip())
    huge = tmp / "huge.pdf"
    with open(huge, "wb") as handle:
        handle.truncate(XE.MAX_PDF_BYTES + 1)
    result = run_cli("list", huge)
    check("an over-budget XFA is refused before it is read",
          result.returncode == 2 and "exceeds" in result.stderr,
          result.stderr.strip())
    fifo = tmp / "pipe.pdf"
    os.mkfifo(fifo)
    try:
        result = run_cli("list", fifo, timeout=5)
    except subprocess.TimeoutExpired:
        check("a FIFO XFA cannot block the helper", False, "timed out")
    else:
        check("a FIFO XFA cannot block the helper", result.returncode == 2
              and "regular file" in result.stderr, result.stderr.strip())
    edits = tmp / "edits.json"
    edits.write_text('{"Maincontent/Header/lastupdate": "2099-01-01"}', encoding="utf-8")
    edit_link = tmp / "edits-link.json"
    edit_link.symlink_to(edits)
    out = tmp / "out.pdf"
    result = run_cli("set", source, out, "--edits", edit_link)
    check("a symlinked edits JSON is refused", result.returncode == 2
          and not out.exists(), result.stderr.strip())


def test_classic_form_edit_and_invariants():
    print("\n== E14 edits only the live datasets packet of a classic XFA form ==")
    tmp = scratch("xfa_e14_classic_")
    source = tmp / "form.pdf"
    output = tmp / "form-edited.pdf"
    _xfa_pdf(source, header=b"%PDF-1.3")
    before_bytes = source.read_bytes()
    before_hash = hashlib.sha256(before_bytes).hexdigest()
    doc0, packets0, refs0 = _read_xfa(source, XE.PdfDocument)
    page0 = doc0.page_count()

    listed = run_cli("list", source, "--paths-only")
    check("list exposes indexed duplicate leaf paths",
          listed.returncode == 0
          and "Maincontent/Humans/humandetails[2]" in listed.stdout
          and "Maincontent/Humans/humandetails[3]" in listed.stdout,
          listed.stdout)
    edits = tmp / "edits.json"
    edits.write_text(
        '{"Maincontent/Humans/humandetails[2]": "line1\\nline2 <&>",'
        ' "Maincontent/Header/lastupdate": "2026-12-27"}',
        encoding="utf-8",
    )
    result = run_cli("set", source, output, "--edits", edits)
    check("set writes and verifies", result.returncode == 0, result.stderr)

    out_bytes = output.read_bytes()
    check("output header is raised to at least 1.7", out_bytes[:8] == b"%PDF-1.7")
    check("only the header and appended update differ from the source",
          out_bytes[8:len(before_bytes)] == before_bytes[8:])
    check("the source file is untouched",
          hashlib.sha256(source.read_bytes()).hexdigest() == before_hash)

    doc1, packets1, _refs1 = _read_xfa(output, XE.PdfDocument)
    check("physical page count is unchanged", doc1.page_count() == page0)
    check("XFA packet names are unchanged", set(packets1) == set(packets0))
    check("every non-datasets XFA packet is byte-identical",
          all(packets0[name].data() == packets1[name].data()
              for name in packets0 if name != "datasets"))
    check("stale decoded-length metadata is dropped on recompression",
          "/DL" not in packets1["datasets"].dictionary)
    xml1 = XE._read_datasets(doc1)[4]
    root1, _single, _elements = XE._initial_leaf_values(xml1)
    fields1 = {path: XE._value_text(el) for path, el in XE._leaves(root1)}
    check("the requested multiline value round-trips",
          fields1["Maincontent/Humans/humandetails[2]"] == "line1\nline2 <&>")
    stdlib = subprocess.run(
        [sys.executable, "-S", str(XFA_EDIT), "get", str(output),
         "Maincontent/Header/lastupdate"],
        cwd=WS, text=True, capture_output=True,
    )
    check("the helper runs with site-packages disabled (stdlib-only)",
          stdlib.returncode == 0 and stdlib.stdout.strip() == "2026-12-27",
          stdlib.stderr)
    check("the CR-bearing untouched field survives serialization",
          fields1["Maincontent/Header/author"] == "A\rB",
          repr(fields1["Maincontent/Header/author"]))
    check("the unreferenced stale dataset object is unchanged",
          doc0.get_object(8).data() == doc1.get_object(8).data())

    diff = run_cli("diff", source, output)
    check("diff reports exactly the two intended fields",
          diff.returncode == 0
          and "2 changed field(s), 0 added, 0 removed." in diff.stdout
          and "datasets" in diff.stdout
          and "config" not in diff.stdout and "form (" not in diff.stdout,
          diff.stdout[-400:])

    source17 = tmp / "form17.pdf"
    _xfa_pdf(source17)
    again = tmp / "again.pdf"
    noop = run_cli("set", source17, again, "--lastupdate", "2026-01-01")
    check("a no-op keeps the same payload bytes", noop.returncode == 0
          and source17.read_bytes() == again.read_bytes(), noop.stderr)

    noeol = tmp / "no-eol.pdf"
    _xfa_pdf(noeol)
    raw = noeol.read_bytes().rstrip(b"\r\n")
    noeol.write_bytes(raw)
    noeol_out = tmp / "no-eol-edited.pdf"
    result = run_cli("set", noeol, noeol_out, "--lastupdate", "2099-01-01")
    check("a source without a trailing EOL gets a separator before the new object",
          result.returncode == 0 and noeol_out.read_bytes()[len(raw):len(raw) + 1] == b"\n",
          result.stderr)

    guarded = run_cli("set", source, source, "--lastupdate", "2099-01-01")
    check("in-place overwrite still needs --in-place",
          guarded.returncode == 2 and "refusing to overwrite" in guarded.stderr,
          guarded.stderr)
    inplace = tmp / "inplace.pdf"
    _xfa_pdf(inplace)
    result = run_cli("set", inplace, inplace, "--in-place",
                     "--lastupdate", "2099-01-01")
    check("--in-place updates the intended file", result.returncode == 0
          and run_cli("get", inplace, "lastupdate").stdout.strip() == "2099-01-01",
          result.stderr)


def test_xref_stream_and_object_stream_input():
    print("\n== E14 reads and updates an xref-stream/object-stream XFA form ==")
    tmp = scratch("xfa_e14_xrefstream_")
    source = tmp / "form.pdf"
    output = tmp / "form-edited.pdf"
    _xfa_pdf(source, xref=True)
    result = run_cli("list", source, "--nonempty")
    check("the object-stream fixture lists dataset answers",
          result.returncode == 0 and "Maincontent/Header/author" in result.stdout,
          result.stderr)
    result = run_cli("set", source, output,
                     "--set", "Maincontent/Header/lastupdate=2099-02-03")
    check("the object-stream fixture edits", result.returncode == 0, result.stderr)
    result = run_cli("get", output, "lastupdate")
    check("the edited value reads back", result.returncode == 0
          and result.stdout.strip() == "2099-02-03", result.stdout)
    doc0, packets0, _ = _read_xfa(source, XE.PdfDocument)
    doc1, packets1, _ = _read_xfa(output, XE.PdfDocument)
    check("xref-stream output keeps page count and non-dataset packets",
          doc1.page_count() == doc0.page_count()
          and all(packets0[name].data() == packets1[name].data()
                  for name in packets0 if name != "datasets"))


def test_skill_and_prompt_scope():
    print("\n== E14 is wired into the skill and the generated prompts ==")
    skill = (WS / "paper-skills" / "paper-revise" / "SKILL.md").read_text(encoding="utf-8")
    rules = (WS / "paper-skills" / "paper-revise" / "references"
             / "edit_rules.md").read_text(encoding="utf-8")
    rules_flat = " ".join(rules.split())
    prompt = (WS / "paper-skills" / "prompts"
              / "address_issues.prompt.md").read_text(encoding="utf-8")
    pipeline = (WS / "paper_pipeline_parts" / "p03_prompts.py").read_text(encoding="utf-8")
    check("the skill names E14 and the helper",
          "E1–E14" in skill and "E14" in skill and "scripts/xfa_edit.py" in skill)
    check("the edit-rules contract has E14 and its scope",
          "E1–E14" in rules and "## E14" in rules
          and "only in its live `datasets` packet" in rules_flat
          and "**never** editable" in rules
          and "Adobe Acrobat" in rules)
    check("the standalone prompt and generated pipeline prompt carry E14",
          "E1–E14" in prompt and "## E14" in prompt
          and "paper-revise/scripts/xfa_edit.py" in pipeline
          and "E1-E14" in pipeline and "fillable dynamic XFA" in pipeline)
    check("the old blanket PDF prohibition is gone from the revise instructions",
          "never pdf/png" not in skill.lower()
          and "never pdf/png" not in prompt.lower())
    check("the README documents the stdlib helper and the exception",
          "scripts/xfa_edit.py" in (WS / "paper-skills" / "README.md").read_text(
              encoding="utf-8"))


def main():
    try:
        test_rejects_non_xfa_and_xdp()
        test_rejects_unsafe_reads()
        test_classic_form_edit_and_invariants()
        test_xref_stream_and_object_stream_input()
        test_skill_and_prompt_scope()
    finally:
        for d in TMPDIRS:
            shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL E14 XFA CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
