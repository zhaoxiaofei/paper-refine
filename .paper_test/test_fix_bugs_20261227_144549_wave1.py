#!/usr/bin/env python3
"""Regression checks for the 2026-12-27T14:45:49 verified-findings wave 1.

Covers the 2 candidates kept in 02_verify_findings/verified_findings:
F38 canonical-w provenance qualification and F39 safe legacy raw-data writes.

Run:  PYTHONDONTWRITEBYTECODE=1 python3 -B .paper_test/test_fix_bugs_20261227_144549_wave1.py
"""
from __future__ import annotations

import contextlib
import importlib.util
import os
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, str(WS))
sys.path.insert(0, str(WS / "agent-common"))

FAILS, TMPDIRS = [], []


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix="fb1227_144549_"):
    d = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(d)
    return d


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = load("pp_1227_144549", WS / "paper_refine_pipeline.py")
prefix_mod = load(
    "ooxml_prefix_1227_144549",
    WS / "paper_docx_format_parts" / "ooxml_prefix.py")

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def test_f38_canonical_w_qualifies_provenance_attrs():
    print("\n== F38: canonical w: parts still qualify unqualified Word attrs ==")
    xml = (
        f'<w:document xmlns:w="{W_NS}"><w:body><w:p author="X" initials="Y" '
        'date="2020"><w:r><w:t>author="X" inside prose</w:t></w:r></w:p>'
        '</w:body></w:document>')
    out = prefix_mod.canonicalize_ooxml_prefixes(xml, qualify_word_attrs=True)
    check("F38 canonical-w start-tag attrs are qualified",
          'w:author="X"' in out and 'w:initials="Y"' in out
          and 'w:date="2020"' in out and ' author="X"' not in out,
          out)
    check("F38 prose containing author=\"X\" is untouched",
          '<w:t>author="X" inside prose</w:t>' in out, out)
    default_out = prefix_mod.canonicalize_ooxml_prefixes(
        f'<document xmlns="{W_NS}"><body><p author="X"/></body></document>',
        qualify_word_attrs=True)
    check("F38 default-namespace control still qualifies",
          'w:author="X"' in default_out, default_out)
    payload = (
        f'<w:document xmlns:w="{W_NS}"><w:body><w:p author="X">'
        '<w:r><w:t>hi</w:t></w:r></w:p></w:body></w:document>').encode()
    pipe_out = pp._normalize_word_prefix(payload)
    check("F38 pipeline sanitizer qualifies canonical-w provenance attrs",
          b'w:author="X"' in pipe_out, pipe_out.decode())
    check("F38 qualify_word_attrs=False keeps the canonical fast path",
          prefix_mod.canonicalize_ooxml_prefixes(xml) == xml)
    foreign = '<root xmlns:w="urn:other"><w:p author="X"/></root>'
    out_foreign = prefix_mod.canonicalize_ooxml_prefixes(
        foreign, qualify_word_attrs=True)
    check("F38 foreign w binding stays unchanged",
          out_foreign == foreign, out_foreign)
    nested = (
        f'<w:document xmlns:w="{W_NS}"><w:body>'
        '<w:p xmlns:w="urn:other" author="X"/></w:body></w:document>')
    out_nested = prefix_mod.canonicalize_ooxml_prefixes(
        nested, qualify_word_attrs=True)
    check("F38 nested foreign w rebinding is not qualified",
          out_nested == nested, out_nested)
    mixed = (
        f'<w:document xmlns:w="{W_NS}"><w:body>'
        '<w:p author="X"/><w:p xmlns:w="urn:other" author="Y"/>'
        '</w:body></w:document>')
    out_mixed = prefix_mod.canonicalize_ooxml_prefixes(
        mixed, qualify_word_attrs=True)
    check("F38 qualification respects scoped w rebinding",
          'w:author="X"' in out_mixed
          and ' author="Y"' in out_mixed
          and 'w:author="Y"' not in out_mixed, out_mixed)


def test_f39_migration_atomic_no_follow():
    print("\n== F39: legacy raw-data migration uses safe atomic no-follow writes ==")
    # Ordinary migration preserves author mode and timestamps.
    base = scratch()
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.txt").write_text("x\n", encoding="utf-8")
    main = pr / "main.md"
    main.write_text("see raw_data/f.txt\n", encoding="utf-8")
    os.chmod(main, 0o640)
    old_mtime = time.time() - 3600
    old_atime = time.time() - 7200
    os.utime(main, (old_atime, old_mtime))
    info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr)))
    st = main.stat()
    check("F39 normal migration repoints the text",
          info.get("migrated") is True
          and "raw-data/f.txt" in main.read_text(encoding="utf-8"),
          str(info))
    check("F39 normal migration preserves mode and timestamps",
          stat.S_IMODE(st.st_mode) == 0o640
          and abs(st.st_mtime - old_mtime) < 2
          and abs(st.st_atime - old_atime) < 2,
          f"mode={oct(stat.S_IMODE(st.st_mode))} "
          f"mtime={st.st_mtime} atime={st.st_atime}")
    check("F39 no temporary sibling is left behind",
          not [p for p in pr.iterdir() if p.name.endswith(".tmp")],
          str([p.name for p in pr.iterdir()]))

    # A read-only file in a read-only legacy directory is still repointed and
    # keeps its author mode and the directory's mode.
    base = scratch()
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.txt").write_text("x\n", encoding="utf-8")
    ro = pr / "main.md"
    ro.write_text("see raw_data/f.txt\n", encoding="utf-8")
    os.chmod(ro, 0o444)
    os.chmod(pr, 0o555)
    try:
        info = pp.migrate_legacy_raw_data_area(SimpleNamespace(pristine=str(pr)))
        file_mode = stat.S_IMODE(ro.stat().st_mode)
        dir_mode = stat.S_IMODE(pr.stat().st_mode)
        repointed = "raw-data/f.txt" in ro.read_text(encoding="utf-8")
    finally:
        os.chmod(pr, 0o755)
    check("F39 read-only package file is repointed and mode is kept",
          info.get("migrated") is True and repointed
          and file_mode == 0o444 and dir_mode == 0o555,
          f"{info} file_mode={oct(file_mode)} dir_mode={oct(dir_mode)}")

    # Deterministic TOCTOU: swap the checked file to an outside symlink after
    # the read and before the write. The outside target must stay untouched.
    base = scratch()
    pr = base / "non-revised"
    (pr / "raw_data").mkdir(parents=True)
    (pr / "raw_data" / "f.txt").write_text("x\n", encoding="utf-8")
    target = pr / "main.md"
    target.write_text("see raw_data/f.txt\n", encoding="utf-8")
    os.chmod(target, 0o640)
    victim = base / "victim.txt"
    victim.write_text("SECRET-OUTSIDE\n", encoding="utf-8")
    original_repoint = pp._repoint_raw_data_text

    def swap_after_read(text):
        new_text, hits = original_repoint(text)
        target.unlink()
        os.symlink(victim, target)
        return new_text, hits

    pp._repoint_raw_data_text = swap_after_read
    try:
        info = pp.migrate_legacy_raw_data_area(
            SimpleNamespace(pristine=str(pr)))
    finally:
        pp._repoint_raw_data_text = original_repoint
    check("F39 symlink swap after the pre-check never writes outside",
          victim.read_text(encoding="utf-8") == "SECRET-OUTSIDE\n",
          victim.read_text(encoding="utf-8"))
    check("F39 the destination path is a safe regular file with the new text",
          not target.is_symlink()
          and "raw-data/f.txt" in target.read_text(encoding="utf-8")
          and stat.S_IMODE(target.stat().st_mode) == 0o640,
          f"{info} mode={oct(stat.S_IMODE(target.stat().st_mode))}")


def main():
    try:
        test_f38_canonical_w_qualifies_provenance_attrs()
        test_f39_migration_atomic_no_follow()
    finally:
        for d in TMPDIRS:
            with contextlib.suppress(OSError):
                for root, dirs, files in os.walk(d):
                    with contextlib.suppress(OSError):
                        os.chmod(root, 0o755)
                shutil.rmtree(d, ignore_errors=True)
    if FAILS:
        print(f"\n{len(FAILS)} CHECK(S) FAILED: " + ", ".join(FAILS))
        return 1
    print("\nALL FIX-BUGS 2026-12-27 14:45:49 WAVE 1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
