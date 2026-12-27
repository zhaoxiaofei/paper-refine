#!/usr/bin/env python3
"""The 14-character content-hash version token: `0x` + 12 lowercase hex digits.

Run:  python3 .paper_test/test_revision_token.py

Asserts:
  * the bundled tool `paper-revise/scripts/revision_token.py` and the pipeline's
    `revision_token_for_dir()` compute the SAME token for the same package;
  * the token is `0x` + the first 12 lowercase hex digits of the normalized
    digest, preserving leading zeros and accepting an all-digit prefix;
  * the token is STABLE across applying it (rename "...-a.md", an existing
    "-0x..." token, ".bib" names and repoint LaTeX references) and
    `--verify <token>` exits 0;
  * every exact `-0x`+12-lowerhex token is removed from hashed content
    EVERYWHERE (external URLs excepted), so reference syntax cannot make the
    content hash depend on the token; longer/non-token hex spellings are kept;
  * a content change makes the token change and `--verify` fail;
  * an old seven-character hex ending is ordinary filename text: it is neither
    a naming token nor stripped from document matching or content references;
  * only a trailing `-0x` + exactly 12 lowercase hex digits is the token: an
    `_0x`, `0X`, 11-digit or 13-digit ending is ordinary filename text in both
    recognizers, and an `_0x` content reference is not normalized away;
  * the payload definition excludes self-written reports, tracked-changes
    auxiliaries and `work/` scratch (changing them does not change the token);
  * the pipeline's document matching strips the new token like legacy
    letter/digit tokens, while a plain trailing number stays distinct;
  * a filename token that contradicts the content-derived token is recorded and
    warned about (never a hard error);
  * reference rewriting is path-aware (sibling/prefix names and same-named
    files in unrenamed directories are untouched), covers extensionless
    bibliography references and two-argument imports, and rollback restores
    bytes even for a non-UTF-8 file or an unwritable reference directory;
  * auxiliary renames respect the code/ and figures/ boundary;
  * the revision/rewrite/integration prompts state the rule and no longer
    carry a live increment instruction.

`PAPER_WS` retargets the suite at another copy of the tree.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paper_rtok", str(WS / "paper_refine_pipeline.py"))
nb = importlib.util.module_from_spec(spec)
sys.modules["paper_rtok"] = nb
spec.loader.exec_module(nb)

SCRIPT = WS / "paper-skills" / "paper-revise" / "scripts" / "revision_token.py"
FAILS = []
TMPDIRS = []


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


def run_script(*args):
    return subprocess.run([sys.executable, str(SCRIPT)] + [str(a) for a in args],
                          capture_output=True, text=True)


def script_token(d: Path) -> str:
    out = run_script(d)
    m = re.search(r"version token:\s*(0x[0-9a-f]{12})", out.stdout)
    if not m:
        raise AssertionError(f"no token in output: {out.stdout!r} {out.stderr!r}")
    return m.group(1)


def make_package(tmp: Path) -> Path:
    (tmp / "ms-a.md").write_text("text body of the revision\n", encoding="utf-8")
    (tmp / "supp-a.tex").write_text(
        "\\addbibresource{refs-a.bib}\n\\includegraphics{fig1.pdf}\n", encoding="utf-8")
    (tmp / "refs-a.bib").write_text("@article{x}\n", encoding="utf-8")
    (tmp / "fig1.pdf").write_bytes(b"%PDF-1.4\n")
    (tmp / "CHANGELOG.md").write_text("a self-written report\n", encoding="utf-8")
    (tmp / "ms-a.tracking-a1.docx").write_bytes(b"auxiliary")
    (tmp / "ms-a.logging-winner1.docx").write_bytes(b"winner auxiliary")
    (tmp / "work").mkdir()
    (tmp / "work" / "scratch.txt").write_text("scratch\n", encoding="utf-8")
    # The author hand-off checklist is not a payload document: the postcheck
    # may create or update it AFTER the stage applied the token.
    (tmp / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "- Supply the accession number.\n", encoding="utf-8")
    return tmp


def test_agreement_and_identity():
    print()
    print("== RT1: the tool and the pipeline agree; the token is 0x + 12 hex ==")
    tmp = make_package(scratch("paper_rtok_"))
    s_tok = script_token(tmp)
    p_tok = nb.revision_token_for_dir(tmp)["token"]
    check("RT1 both implementations print a 14-character 0x token",
          len(s_tok) == len(p_tok) == 14 and re.fullmatch(r"0x[0-9a-f]{12}", s_tok),
          f"{s_tok} {p_tok}")
    check("RT1 the tool and the pipeline agree", s_tok == p_tok, f"{s_tok} vs {p_tok}")
    check("RT1 the token counts only the payload files",
          nb.revision_token_for_dir(tmp)["files"] == 4,
          str(nb.revision_token_for_dir(tmp)))
    # The digest's FIRST 12 hex digits are used verbatim, so a leading zero and
    # an all-digit prefix survive (the old a-f window rule is gone).
    for label, fn in (("script", None), ("pipeline", nb._content_token_from_digest)):
        if fn is None:
            spec2 = importlib.util.spec_from_file_location("rtok_mod", str(SCRIPT))
            mod = importlib.util.module_from_spec(spec2)
            spec2.loader.exec_module(mod)
            fn = mod.content_token_from_digest
        check(f"RT1 {label} preserves leading zeros",
              fn("000123456789abcdef") == "0x000123456789",
              fn("000123456789abcdef"))
        check(f"RT1 {label} accepts an all-digit prefix",
              fn("1234567890123456") == "0x123456789012",
              fn("1234567890123456"))
    before = (s_tok, p_tok)
    (tmp / "README-AUTHOR-TO-COMPLETE.md").write_text(
        "- Supply the accession number.\n- Confirm the ORCID.\n", encoding="utf-8")
    check("RT1 the hand-off README is excluded from the token in BOTH implementations",
          script_token(tmp) == before[0]
          and nb.revision_token_for_dir(tmp)["token"] == before[1],
          f"{before} -> {script_token(tmp)}/{nb.revision_token_for_dir(tmp)['token']}")


def test_stability_and_verification():
    print()
    print("== RT2: applying the token does not change it; --verify proves it ==")
    tmp = make_package(scratch("paper_rtok_apply_"))
    tok = script_token(tmp)
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT2 the rename pass reports success", res.get("ok") is True, str(res))
    editable = [p.name for p in tmp.iterdir()
                if p.suffix.lower() in (".md", ".tex", ".bib")
                and p.name.lower() not in ("changelog.md", "readme-author-to-complete.md")]
    check("RT2 every editable document carries the new token",
          bool(editable) and all(("0x" in name) for name in editable),
          str(sorted(p.name for p in tmp.iterdir())))
    after = script_token(tmp)
    check("RT2 the token is unchanged after rename + repoint", after == tok, f"{tok} -> {after}")
    ver = run_script(tmp, "--verify", tok)
    check("RT2 --verify exits 0 and prints OK",
          ver.returncode == 0 and "OK" in ver.stdout, ver.stdout + ver.stderr)
    info = nb.revision_token_for_dir(tmp)
    check("RT2 the pipeline marks the applied token as consistent",
          info["token"] == tok and info["consistent"] is True
          and info["tokens_seen"] == [tok], str(info))
    (tmp / f"ms-{tok}.md").write_text("a DIFFERENT body\n", encoding="utf-8")
    check("RT2 a content change changes the token",
          nb.revision_token_for_dir(tmp)["token"] != tok)
    ver2 = run_script(tmp, "--verify", tok)
    check("RT2 --verify fails on a changed package", ver2.returncode == 1
          and "MISMATCH" in ver2.stdout, ver2.stdout)


def test_reference_rewrite_stability():
    print()
    print("== RT2b: bibliography/import references stay stable across apply ==")
    tmp = scratch("paper_rtok_refs_")
    (tmp / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\bibliography{refs}\n"
        "\\subimport{sections/}{sec1}\n"
        "\\inputminted{python}{code/plot.py}\n"
        "\\end{document}\n", encoding="utf-8")
    (tmp / "refs.bib").write_text("@article{x}\n", encoding="utf-8")
    (tmp / "sections").mkdir()
    (tmp / "sections" / "sec1.tex").write_text("section text\n", encoding="utf-8")
    (tmp / "code").mkdir()
    (tmp / "code" / "plot.py").write_text("print('x')\n", encoding="utf-8")
    tok = script_token(tmp)
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT2b apply succeeds on a reference package", res.get("ok") is True, str(res))
    main = next(p for p in tmp.iterdir() if p.name.startswith("main-") and p.suffix == ".tex")
    text = main.read_text(encoding="utf-8")
    check("RT2b extensionless \\bibliography is repointed",
          f"\\bibliography{{refs-{tok}}}" in text, text)
    check("RT2b two-argument \\subimport is repointed",
          f"\\subimport{{sections/}}{{sec1-{tok}}}" in text, text)
    check("RT2b the imported section really exists",
          (tmp / "sections" / f"sec1-{tok}.tex").is_file())
    check("RT2b \\inputminted leaves a renamed code file in a non-tokenized area alone",
          "\\inputminted{python}{code/plot.py}" in text, text)
    check("RT2b the token is unchanged after bibliography/import repointing",
          nb.revision_token_for_dir(tmp)["token"] == tok,
          nb.revision_token_for_dir(tmp))


def test_optional_argument_reference_stability():
    print()
    print("== RT2c: reference commands with a braced optional argument stay stable ==")
    tmp = scratch("paper_rtok_optarg_")
    (tmp / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\addbibresource[location={local}]{refs}\n"
        "\\includegraphics[width={0.5\\linewidth}]{fig.jpg}\n"
        "\\end{document}\n", encoding="utf-8")
    (tmp / "refs.bib").write_text("@article{x}\n", encoding="utf-8")
    (tmp / "fig.jpg").write_bytes(b"\xff\xd8\xff")
    tok = script_token(tmp)
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT2c apply succeeds with braced optional arguments",
          res.get("ok") is True, str(res))
    main = next((p for p in tmp.iterdir()
                 if p.name.startswith("main-") and p.suffix == ".tex"), None)
    text = main.read_text(encoding="utf-8") if main else ""
    check("RT2c the optional-arg bibliography reference is repointed",
          bool(main) and f"\\addbibresource[location={{local}}]{{refs-{tok}}}" in text,
          text)
    check("RT2c both implementations keep the same stable token after apply",
          nb.revision_token_for_dir(tmp)["token"] == tok and script_token(tmp) == tok,
          f"{tok} vs pipeline={nb.revision_token_for_dir(tmp)['token']} "
          f"script={script_token(tmp)}")


def test_payload_exclusions():
    print()
    print("== RT3: reports/auxiliaries/scratch never enter the token ==")
    tmp = make_package(scratch("paper_rtok_payload_"))
    tok = script_token(tmp)
    (tmp / "CHANGELOG.md").write_text("a rewritten report with new text\n", encoding="utf-8")
    (tmp / "REVISION_REPORT.md").write_text("more self-written text\n", encoding="utf-8")
    (tmp / "work" / "scratch.txt").write_text("different scratch\n", encoding="utf-8")
    (tmp / "ms-a.logging-a2.docx").write_bytes(b"another auxiliary")
    (tmp / "ms-a.tracking-wstruct1.docx").write_bytes(b"a third auxiliary")
    (tmp / "ms-a.logging-winner3.bib").write_bytes(b"winner auxiliary")
    check("RT3 the token survives report/aux/scratch edits",
          script_token(tmp) == tok and nb.revision_token_for_dir(tmp)["token"] == tok)
    (tmp / "_pipeline_done.json").write_text('{"stage": "revise", "status": "complete"}\n',
                                             encoding="utf-8")
    (tmp / "scores.json").write_text('{"rows": []}\n', encoding="utf-8")
    check("RT3b a package carrying completion signals keeps its token",
          script_token(tmp) == tok and nb.revision_token_for_dir(tmp)["token"] == tok)
    check("RT3b both implementations still agree with a completion signal inside",
          script_token(tmp) == nb.revision_token_for_dir(tmp)["token"],
          f"{script_token(tmp)} vs {nb.revision_token_for_dir(tmp)['token']}")
    check("RT3b the signal is not counted as a payload file",
          nb.revision_token_for_dir(tmp)["files"] == 4,
          str(nb.revision_token_for_dir(tmp)))
    (tmp / "REPAIR_LEDGER.json").write_text('{"rows": []}\n', encoding="utf-8")
    (tmp / "REPAIR_LEDGER-v2.md").write_text("# re-validation ledger\n", encoding="utf-8")
    check("RT3c a package carrying the repair ledger keeps its token",
          script_token(tmp) == tok and nb.revision_token_for_dir(tmp)["token"] == tok,
          f"{script_token(tmp)} vs {nb.revision_token_for_dir(tmp)['token']}")
    check("RT3c both implementations agree with a repair ledger inside",
          script_token(tmp) == nb.revision_token_for_dir(tmp)["token"])
    check("RT3c the repair ledger is not counted as a payload file",
          nb.revision_token_for_dir(tmp)["files"] == 4,
          str(nb.revision_token_for_dir(tmp)))


def test_matching_and_recording():
    print()
    print("== RT4: the new token is stripped in matching; old 7-hex is text ==")
    tok = "0x0123456789ab"
    a = nb._doc_key(f"cnb01B-2-mainText-{tok}.docx")
    b = nb._doc_key("cnb01B-2-mainText-b.docx")
    check("RT4 _doc_key strips the new token like a legacy letter", a == b, f"{a!r} vs {b!r}")
    check("RT4 a numbered family member is not mistaken for a version token",
          nb._doc_key("SI-Table-1.csv") != nb._doc_key("SI-Table-2.csv"))
    check("RT4 an old 7-hex ending is ordinary filename text",
          nb._doc_key("cnb01B-2-mainText-4f3a9c1.docx")
          != nb._doc_key("cnb01B-2-mainText.docx"))
    tmp = make_package(scratch("paper_rtok_rec_"))
    rec, warns = {}, []
    nb._record_revision_token(rec, tmp, warns)
    check("RT4 the package token is recorded on the run record",
          rec.get("revision_token", {}).get("token") == script_token(tmp))
    bad = scratch("paper_rtok_bad_")
    (bad / "ms-0xdeadbeefcafe.md").write_text(
        "content that does not hash to that token\n", encoding="utf-8")
    rec2, warns2 = {}, []
    nb._record_revision_token(rec2, bad, warns2)
    check("RT4 a contradictory filename token is warned about, not fatal",
          warns2 and "token mismatch" in warns2[0], str(warns2))


def test_old_seven_character_endings():
    print()
    print("== RT4b: old seven-character endings are never tokens ==")
    tmp = scratch("paper_rtok_old7_")
    (tmp / "main-4f3a9c1.md").write_text("\\input{supp-4f3a9c1}\n", encoding="utf-8")
    (tmp / "supp-4f3a9c1.tex").write_text("supp\n", encoding="utf-8")
    info = nb.revision_token_for_dir(tmp)
    check("RT4b an old 7-hex name is not naming evidence",
          info["tokens_seen"] == [] and info["hex_tokens"] == [] and info["consistent"] is False,
          str(info))
    names = sorted(p.name for p in tmp.iterdir())
    check("RT4b the old 7-hex ending stays in the normalized hash",
          nb._normalize_version_refs(b"supp-4f3a9c1.tex", []) == b"supp-4f3a9c1.tex",
          repr(nb._normalize_version_refs(b"supp-4f3a9c1.tex", [])))
    tok = script_token(tmp)
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT4b applying the new token appends to an old 7-hex name",
          res.get("ok") is True
          and (tmp / f"main-4f3a9c1-{tok}.md").is_file()
          and (tmp / f"supp-4f3a9c1-{tok}.tex").is_file(),
          str(res) + " names=" + str(sorted(p.name for p in tmp.iterdir())))
    check("RT4b the token stays stable with old 7-hex text in the name",
          nb.revision_token_for_dir(tmp)["token"] == tok,
          f"{tok} -> {nb.revision_token_for_dir(tmp)['token']}")
    check("RT4b the old 7-hex text is still in the normalized reference",
          nb._normalize_version_refs(
              f"\\input{{supp-4f3a9c1-{tok}}}".encode(), [tok])
          == b"\\input{supp-4f3a9c1}", "normalizer removed the old suffix")


def test_token_boundaries_and_reference_spelling():
    print()
    print("== RT9: only a trailing -0x+12-lowercase-hex is a token (R01) ==")
    spec2 = importlib.util.spec_from_file_location("rtok_mod", str(SCRIPT))
    rt = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(rt)
    tok = "0x0123456789ab"

    def pipeline_filename_token(name):
        m = nb.DOC_TOKEN_RE.search(Path(name).stem)
        return m.group(0)[1:] if m else None

    for name in (f"ms-{tok}.md", f"main-{tok}.tex"):
        check(f"RT9 both recognizers accept the exact -0x spelling in {name}",
              rt.filename_token(name) == tok
              and pipeline_filename_token(name) == tok,
              f"{rt.filename_token(name)!r} vs {pipeline_filename_token(name)!r}")
    for name in ("ms_0x0123456789ab.md", "ms_0X0123456789ab.md",
                 "ms-0x0123456789a.md", "ms-0x0123456789abc.md"):
        check(f"RT9 neither recognizer accepts {name}",
              rt.filename_token(name) is None
              and pipeline_filename_token(name) is None,
              f"{rt.filename_token(name)!r} vs {pipeline_filename_token(name)!r}")

    tmp = scratch("paper_rtok_boundary_")
    (tmp / "ms_0x0123456789ab.md").write_text(
        "\\input{refs_0x0123456789ab.bib}\n", encoding="utf-8")
    (tmp / "refs.bib").write_text("@article{x}\n", encoding="utf-8")
    s_info = json.loads(run_script(tmp, "--json").stdout)
    p_info = nb.revision_token_for_dir(tmp)
    check("RT9 an _0x filename is not naming evidence in either implementation",
          s_info["tokens_seen"] == [] and p_info["tokens_seen"] == [],
          f"{s_info['tokens_seen']} vs {p_info['tokens_seen']}")
    check("RT9 both implementations derive the same token for an _0x package",
          s_info["token"] == p_info["token"],
          f"{s_info['token']} vs {p_info['token']}")

    ref = b"\\input{refs_0x0123456789ab.bib}"
    exact = b"\\input{refs-0x0123456789ab.bib}"
    check("RT9 content_token_free leaves an _0x reference alone",
          rt.content_token_free(ref, [tok]) == ref,
          repr(rt.content_token_free(ref, [tok])))
    check("RT9 _normalize_version_refs leaves an _0x reference alone",
          nb._normalize_version_refs(ref, [tok]) == ref,
          repr(nb._normalize_version_refs(ref, [tok])))
    check("RT9 content_token_free still strips the exact -0x reference",
          rt.content_token_free(exact, [tok]) == b"\\input{refs.bib}",
          repr(rt.content_token_free(exact, [tok])))
    check("RT9 _normalize_version_refs still strips the exact -0x reference",
          nb._normalize_version_refs(exact, [tok]) == b"\\input{refs.bib}",
          repr(nb._normalize_version_refs(exact, [tok])))

    # The new token is removed EVERYWHERE, not just in recognized reference
    # positions; only an external URL is preserved. Legacy tokens stay
    # reference-only.
    removed = [
        (b"see supp-0x0123456789ab here", b"see supp here"),
        (b"\\myinput{supp-0x0123456789ab}", b"\\myinput{supp}"),
        (b'{"file": "supp-0x0123456789ab"}', b'{"file": "supp"}'),
        (b"supp-0x0123456789ab.tex", b"supp.tex"),
        (b"\\addbibresource[location={local}]{refs-0x0123456789ab}",
         b"\\addbibresource[location={local}]{refs}"),
    ]
    for raw, want in removed:
        p = nb._normalize_version_refs(raw, [tok])
        s = rt.content_token_free(raw, [tok])
        check(f"RT9 the new token is removed everywhere: {raw[:36]!r}",
              p == s == want, f"{p!r} vs {s!r}")
    kept = [
        b"https://example.org/x-0x0123456789ab.tex",
        b"foo-0x0123456789abc",
        b"foo-0x0123456789abz",
        b"foo_0x0123456789ab",
        b"foo-0X0123456789ab",
        b"0x0123456789ab",
    ]
    for raw in kept:
        p = nb._normalize_version_refs(raw, [tok])
        s = rt.content_token_free(raw, [tok])
        check(f"RT9 a non-token/longer hex/URL spelling is kept: {raw[:36]!r}",
              p == s == raw, f"{p!r} vs {s!r}")


def test_reference_rewrite_paths():
    print()
    print("== RT7: reference rewriting is path-aware (F02/F03) ==")
    # prefix sibling: `main` and `main-supp` are both renamed, but `main` must
    # not be replaced inside `main-supp`.
    tmp = scratch("paper_rtok_path_")
    (tmp / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        "\\input{main-supp}\n\\includegraphics{main-fig.pdf}\n"
        "\\input{figures/figure-main}\n\\input{code/main.tex}\n"
        "\\end{document}\n", encoding="utf-8")
    (tmp / "main-supp.tex").write_text("supp\n", encoding="utf-8")
    (tmp / "main-fig.pdf").write_bytes(b"%PDF-1.4\n")
    (tmp / "figures").mkdir()
    (tmp / "figures" / "figure-main.tex").write_text("fig\n", encoding="utf-8")
    (tmp / "code").mkdir()
    (tmp / "code" / "main.tex").write_text("code\n", encoding="utf-8")
    tok = script_token(tmp)
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT7 apply succeeds", res.get("ok") is True, str(res))
    main = next(p for p in tmp.iterdir() if p.name.startswith("main-") and p.suffix == ".tex")
    text = main.read_text(encoding="utf-8")
    check("RT7 a prefix sibling is renamed once, not twice",
          f"\\input{{main-supp-{tok}}}" in text, text)
    check("RT7 an unrenamed prefix sibling reference is untouched",
          "\\includegraphics{main-fig.pdf}" in text, text)
    check("RT7 a same-named file in an unrenamed directory is untouched",
          "\\input{figures/figure-main}" in text and "\\input{code/main.tex}" in text, text)


def test_rollback_and_boundary():
    print()
    print("== RT8: non-UTF-8 bytes, unwritable refs and code/ artwork (F05/F06/F07) ==")
    tmp = scratch("paper_rtok_latin1_")
    (tmp / "main.tex").write_bytes(b"caf\xe9\n\\input{supp}\n")
    (tmp / "supp.tex").write_bytes(b"supp\n")
    res = nb.apply_revision_token_to_dir(tmp)
    tok = res.get("token")
    main = next(p for p in tmp.iterdir() if p.name.startswith("main-") and p.suffix == ".tex")
    check("RT8 a Latin-1 byte survives the rename/repoint pass",
          res.get("ok") is True and b"caf\xe9" in main.read_bytes(), str(res) + " " + repr(main.read_bytes()))

    if hasattr(os, "geteuid") and os.geteuid() != 0:
        tmp2 = scratch("paper_rtok_unwritable_")
        (tmp2 / "main.tex").write_text("\\input{supp}\n", encoding="utf-8")
        (tmp2 / "supp.tex").write_text("supp\n", encoding="utf-8")
        (tmp2 / "refs").mkdir()
        (tmp2 / "refs" / "notes.json").write_text('{"ref": "main.tex"}\n', encoding="utf-8")
        os.chmod(tmp2 / "refs", 0o555)
        try:
            res2 = nb.apply_revision_token_to_dir(tmp2)
        finally:
            os.chmod(tmp2 / "refs", 0o755)
        check("RT8 an unwritable reference returns the documented dict",
              isinstance(res2, dict) and res2.get("ok") is False, str(res2))
        check("RT8 the failed pass restores the pre-pass names and bytes",
              sorted(p.name for p in tmp2.iterdir()) == ["main.tex", "refs", "supp.tex"]
              and (tmp2 / "main.tex").read_text(encoding="utf-8") == "\\input{supp}\n",
              str(sorted(p.name for p in tmp2.iterdir())))

    tmp3 = scratch("paper_rtok_codeaux_")
    (tmp3 / "main.md").write_text("body\n", encoding="utf-8")
    (tmp3 / "code").mkdir()
    (tmp3 / "code" / "helper.tracking-original.docx").write_bytes(b"aux")
    res3 = nb.apply_revision_token_to_dir(tmp3)
    check("RT8 a code/ tracking auxiliary keeps its name",
          res3.get("ok") is True
          and (tmp3 / "code" / "helper.tracking-original.docx").is_file()
          and not any(p.name.startswith("helper-") for p in (tmp3 / "code").iterdir()),
          str(res3) + " " + str(sorted(p.name for p in (tmp3 / "code").iterdir())))


def test_evidence_area_names_are_not_naming_evidence():
    print()
    print("== RT6: a token inside a READ-ONLY evidence area is not naming evidence ==")
    tok = "0x0123456789ab"
    tmp = make_package(scratch("paper_rtok_ev_"))
    (tmp / "raw-data").mkdir()
    (tmp / "raw-data" / f"results-{tok}.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    script_info = json.loads(run_script(tmp, "--json").stdout)
    pipe_info = nb.revision_token_for_dir(tmp)
    check("RT6 both implementations compute the same token",
          script_info["token"] == pipe_info["token"],
          f"{script_info['token']} vs {pipe_info['token']}")
    check("RT6 both count the evidence file in the content hash",
          script_info["files"] == pipe_info["files"] == 5,
          f"{script_info['files']} vs {pipe_info['files']}")
    check("RT6 both treat the evidence-area name as NO naming evidence",
          script_info["hex_tokens"] == pipe_info["hex_tokens"] == []
          and script_info["tokens_seen"] == pipe_info["tokens_seen"] == ["a"]
          and info_token_not_in(pipe_info, tok)
          and script_info["consistent"] == pipe_info["consistent"] is False,
          f"{script_info} vs {pipe_info}")
    (tmp / "ms-a.md").rename(tmp / f"ms-{tok}.md")
    script_info = json.loads(run_script(tmp, "--json").stdout)
    pipe_info = nb.revision_token_for_dir(tmp)
    check("RT6 a token OUTSIDE the evidence area is still naming evidence",
          script_info["hex_tokens"] == pipe_info["hex_tokens"] == [tok]
          and script_info["tokens_seen"] == pipe_info["tokens_seen"] == sorted(["a", tok])
          and script_info["consistent"] is False and pipe_info["consistent"] is False,
          f"{script_info} vs {pipe_info}")
    store = tmp.parent / (tmp.name + "_store") / "non-revised"
    store.mkdir(parents=True)
    real = store / "raw-data"
    (tmp / "raw-data").rename(real)
    os.symlink(os.path.relpath(real, tmp), tmp / "raw-data")
    linked_script = json.loads(run_script(tmp, "--json").stdout)
    linked_pipe = nb.revision_token_for_dir(tmp)
    check("RT6 a LINKED evidence area hashes like the real one, in both",
          linked_script["token"] == linked_pipe["token"] == script_info["token"]
          and linked_script["files"] == linked_pipe["files"] == 5
          and linked_script["hex_tokens"] == linked_pipe["hex_tokens"] == [tok],
          f"{linked_script} vs {linked_pipe}")


def info_token_not_in(info, token):
    return token not in (info.get("tokens_seen") or []) \
        and token not in (info.get("hex_tokens") or [])


def test_submitted_scope_and_auxiliaries():
    print()
    print("== RT11: tokenization is scoped to submi* documents and their auxiliaries ==")
    tmp = scratch("paper_rtok_scope_")
    (tmp / "submi").mkdir()
    (tmp / "submi" / "main.md").write_text("submitted manuscript\n", encoding="utf-8")
    (tmp / "submi" / "main.tracking-a1.docx").write_bytes(b"tracking auxiliary")
    (tmp / "other-0xdeadbeefcafe.md").write_text("not submitted\n", encoding="utf-8")
    tok = nb.revision_token_for_dir(tmp)["token"]
    res = nb.apply_revision_token_to_dir(tmp)
    check("RT11 the scoped rename pass succeeds", res.get("ok") is True, res)
    check("RT11 the submitted document is renamed",
          (tmp / "submi" / f"main-{tok}.md").is_file(), sorted(p.name for p in (tmp / "submi").iterdir()))
    check("RT11 its tracking auxiliary follows the parent",
          (tmp / "submi" / f"main-{tok}.tracking-a1.docx").is_file(),
          sorted(p.name for p in (tmp / "submi").iterdir()))
    check("RT11 a non-submitted document keeps its name",
          (tmp / "other-0xdeadbeefcafe.md").is_file(), [p.name for p in tmp.iterdir()])
    # A stale token on a non-submitted editable document must not make the
    # submission's evidence inconsistent and roll the whole rename back.
    info = nb.revision_token_for_dir(tmp)
    check("RT11 non-submitted stale tokens do not break submission consistency",
          info.get("consistent") is True, info)


def test_standalone_bookkeeping_parity():
    print()
    print("== RT10: the standalone skill fallback matches the shared bookkeeping rule ==")
    root = scratch("paper_rtok_standalone_")
    script = root / "paper-skills" / "paper-revise" / "scripts" / "revision_token.py"
    script.parent.mkdir(parents=True)
    shutil.copyfile(SCRIPT, script)
    spec = importlib.util.spec_from_file_location("rtok_standalone", str(script))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["rtok_standalone"] = mod
    spec.loader.exec_module(mod)
    names = ["main.md", "README-AUTHOR-PROVIDED-INSTRUCTION.xml",
             "README-AUTHOR-PROVIDED-INSTRUCTION.md",
             "README-DIRECTORY-STRUCTURE.md", "README-DIRECTORY-STRUCURE.md",
             "README-REVISION-GUIDELINE.md", "paper-refine.config.json",
             "change-history.md", "CHANGELOG.md", "scores.json"]
    bad = [n for n in names
           if bool(mod.BOOKKEEPING_NAME_RE.match(n))
           != bool(nb.BOOKKEEPING_NAME_RE.match(n))]
    check("RT10 standalone fallback bookkeeping matches the shared rule",
          not bad, str(bad))


def test_prompts():
    print()
    print("== RT5: the prompts state the 0x+12 content-hash rule ==")
    sb = Path(tempfile.mkdtemp(prefix="paper_rtok_prompt_"))
    TMPDIRS.append(sb)
    texts = {"revise": nb.revise_prompt(sb, "r1_a2_revise", 1),
             "rewrite": nb.rewrite_prompt(sb, "r1_wstruct1", 1),
             "integrate": nb.integrate_prompt(sb, "r1_i1", 1, "a1", ["wstruct1"]),
             "judge": nb.judge_prompt(sb, "r1_judge_t1_j1", 1, "t1", 1, 3, ["v1"])}
    for name in ("revise", "rewrite", "integrate"):
        t = " ".join(texts[name].split())
        check(f"RT5 {name} prompt names revision_token.py",
              "revision_token.py" in t)
        check(f"RT5 {name} prompt states 0x + 12 lowercase hex",
              "0x" in t and "12 lowercase hex" in t)
        check(f"RT5 {name} prompt withdraws the increment rule",
              "INCREMENT" in t.upper() and "withdrawn" in t.lower())
        check(f"RT5 {name} prompt requires --verify",
              "--verify" in t)
        check(f"RT5 {name} prompt has no live 7-character rule",
              "7-character" not in t and "7 hex" not in t.lower())
        check(f"RT5 {name} prompt uses no underscore new-token example",
              "manuscript_<token>.tex" not in t)
    for rel in (Path("paper-skills") / "paper-revise" / "SKILL.md",
                Path("paper-skills") / "prompts" / "address_issues.prompt.md"):
        text = (WS / rel).read_text(encoding="utf-8")
        check(f"RT5 {rel} uses the hyphen new-token example",
              "manuscript-<token>.tex" in text
              and "manuscript_<token>.tex" not in text)
    check("RT5 judge prompt treats a token/rename difference as a rename",
          "content-hash version token" in " ".join(texts["judge"].split()))


def main() -> int:
    for fn in (test_agreement_and_identity, test_stability_and_verification,
               test_reference_rewrite_stability,
               test_optional_argument_reference_stability, test_payload_exclusions,
               test_matching_and_recording, test_old_seven_character_endings,
               test_token_boundaries_and_reference_spelling,
               test_reference_rewrite_paths, test_rollback_and_boundary,
               test_evidence_area_names_are_not_naming_evidence,
               test_submitted_scope_and_auxiliaries,
               test_standalone_bookkeeping_parity, test_prompts):
        try:
            fn()
        except Exception as e:                                   # noqa: BLE001
            check(f"{fn.__name__} completed", False, f"{type(e).__name__}: {e}")
    cleanup()
    print()
    if FAILS:
        print(f"{len(FAILS)} FAILURE(S): " + "; ".join(FAILS))
        return 1
    print("ALL REVISION-TOKEN CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
