#!/usr/bin/env python3
"""Fix-bugs regressions for the 2026-12-14 wave.

Four changes are pinned here:

1. The bounded write repair's quotes are VISIBLE text, and its refusal names the
   failed rule. A formatting-only DOCX change can never be authorized by a text
   quote -- the deterministic format fixer owns table geometry (FMT-TB4/TB5) --
   so the auditor must not plan it as a row, and a ledger quote is never markup.

2. `setup` fuzzy-matches the SHIPPED `venue_profiles/` store (case and every
   non-alphanumeric character ignored, ONE edit tolerated), carries a unique
   match into the new root, AUTHORS the JSON profile when nothing matches
   (`--force-rebuild-profile` rebuilds even a match), and can POSTPONE the build
   with `--no-build-profile` for run/run-decide. `add-venue` keeps the same
   reuse guard for a manual download.

3. `--tolerate-author-tokens` makes author-only markers
   (AUTHOR_TO_COMPLETE, not-yet-filled, still_missing, ...) ACCEPTED so the
   stage passes; off by default, where the stage FAILS and retries. The markers
   are recorded as a named gap.

4. The prompt/repair contracts above are tested against the rendered prompts.

Run:  python3 .paper_test/test_fix_bugs_20261214_wave1.py
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import subprocess
import sys
import os
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import escape

WS = Path(__file__).resolve().parent.parent
PIPELINE = WS / "paper_refine_pipeline.py"
FAILS = []
TMPDIRS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


pp = _load("fix_20261214", PIPELINE)


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def scratch(prefix: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix=prefix))
    TMPDIRS.append(tmp)
    return tmp


W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_DOCX_HEAD = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              f'<w:document xmlns:w="{W_NS}"><w:body>')


def _docx(path: Path, paragraphs: list, table_width: int = None) -> None:
    """A minimal DOCX whose visible text is `paragraphs`."""
    body = "".join(f"<w:p><w:r><w:t>{escape(t)}</w:t></w:r></w:p>"
                   for t in paragraphs)
    if table_width is not None:
        body = (f'<w:tbl><w:tblPr><w:tblW w:type="dxa" w:w="{table_width}"/>'
                '</w:tblPr>'
                f'<w:tblGrid><w:gridCol w:w="{table_width}"/></w:tblGrid>'
                '<w:tr><w:tc>'
                f'<w:tcPr><w:tcW w:type="dxa" w:w="{table_width}"/></w:tcPr>'
                "<w:p><w:r><w:t>Corroborated</w:t></w:r></w:p>"
                "</w:tc></w:tr></w:tbl>") + body
    xml = _DOCX_HEAD + body + "</w:body></w:document>"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", xml)


def plan_row(rel: str = "doc.docx", row_id: str = "S20") -> dict:
    return {"id": row_id, "file": rel, "location": "line 1", "wrong": "Alpha beta.",
            "correct": "Alpha gamma.", "basis": "doc.docx:1", "edit": "replace",
            "evidence": "doc.docx:1"}


def ledger_of(tmp: Path, rows: list) -> Path:
    p = tmp / "LEDGER.json"
    p.write_text(json.dumps({"rows": rows}), encoding="utf-8")
    return p


def repair_error(pre: Path, post: Path, plan: list, rows: list):
    try:
        pp._write_repair_check(pre, post, plan, ledger_of(post.parent, rows))
        return ""
    except ValueError as exc:
        return str(exc)


# --------------------------------------------------------------------------
# 1. bounded write repair: visible-text quotes only, named refusals
# --------------------------------------------------------------------------
def test_repair_quotes() -> None:
    print("\n== write repair: visible-text quotes and named refusals ==")
    d = scratch("fb1214_repair_")
    pre, post = d / "pre", d / "post"
    (pre / "sub").mkdir(parents=True)
    (post / "sub").mkdir(parents=True)
    rel = "sub/doc.docx"

    # (a) the ledger quotes OOXML markup instead of the visible text (the exact
    #     2026-12-13 attempt-1 failure: <w:tbl> fragments in before/after).
    _docx(pre / rel, ["Alpha beta. Keep."])
    _docx(post / rel, ["Alpha gamma. Keep."])
    err = repair_error(pre, post, [plan_row(rel)], [{
        "id": "S20", "verdict": "confirmed",
        "reason": "re-opened doc.docx and replaced the header run",
        "before": '<w:tbl><w:tblPr><w:tblW w:type="dxa" w:w="1247"/></w:tblPr>',
        "after": '<w:tbl><w:tblPr><w:tblW w:type="dxa" w:w="1550"/></w:tblPr>'}])
    check("a ledger quoting raw OOXML is refused as markup",
          "quotes raw OOXML/markup" in err, err[:180])

    # (b) a real text change outside the confirmed quote names the failed side.
    _docx(pre / rel, ["Alpha beta. Gamma delta."])
    _docx(post / rel, ["Alpha beta. Gamma OMEGA."])
    err = repair_error(pre, post, [plan_row(rel)], [{
        "id": "S20", "verdict": "confirmed",
        "reason": "re-opened doc.docx and quoted the untouched first sentence",
        "before": "Alpha beta.", "after": "Alpha BETA."}])
    check("an uncovered text change names the failed quoted side",
          "outside the confirmed rows' quoted" in err
          and rel in err, err[:220])
    check("the old bare message is no longer the whole refusal",
          err.strip() != f"repair changed text outside its confirmed quotes: {rel}")

    # (c) a formatting-only DOCX change (identical visible text) is refused with
    #     its own reason: no text quote can authorize table geometry.
    _docx(pre / rel, ["Body."], table_width=1247)
    _docx(post / rel, ["Body."], table_width=1550)
    err = repair_error(pre, post, [plan_row(rel)], [{
        "id": "S20", "verdict": "confirmed",
        "reason": "re-opened doc.docx; the width swap leaves all text identical",
        "before": "Corroborated", "after": "Corroborated"}])
    check("a visible-text-identical DOCX change says so",
          "changed outside its visible text" in err, err[:220])

    # (d) a visible-text quote that covers the real change still passes.
    _docx(pre / rel, ["Alpha beta. Keep."])
    _docx(post / rel, ["Alpha gamma. Keep."])
    try:
        pp._write_repair_check(pre, post, [plan_row(rel)], ledger_of(d, [{
            "id": "S20", "verdict": "confirmed", "reason": "re-opened doc.docx",
            "before": "Alpha beta.", "after": "Alpha gamma."}]))
        check("a visible-text quote covering the change is accepted", True)
    except ValueError as exc:
        check("a visible-text quote covering the change is accepted", False, str(exc)[:200])

    # (e) the contract itself says both rules, in the audit and the repair prompt.
    audit_prompt = _audit_prompt_text()
    repair_src = inspect.getsource(pp.audit_write_output)
    check("the audit prompt defines a row as a visible-text correction",
          "VISIBLE-TEXT correction" in audit_prompt)
    check("the audit prompt forbids quoting OOXML/XML markup",
          "NEVER quote OOXML/XML markup" in audit_prompt)
    check("the audit prompt routes formatting-only changes to the format fixer",
          "formatting-only change" in audit_prompt
          and "deterministic format fixer" in audit_prompt, audit_prompt[-500:])
    check("the repair prompt quotes the visible paragraph text for a DOCX",
          "VISIBLE paragraph text" in repair_src)
    check("the repair prompt rejects an unquotable formatting-only row",
          "formatting-only" in repair_src)


def _audit_prompt_text() -> str:
    """The prompt `_write_audit` would hand the auditor (no session is run)."""
    captured = {}
    original = pp._write_session

    def fake(session, parent, cmd, timeout, prompt, stage, prepare, check, *, selected=None):
        captured["prompt"] = prompt
        return ([], []), {"attempt": 1}

    pp._write_session = fake
    try:
        pp._write_audit(Path("/nonexistent"), {"kind": "template-rewrite"}, [],
                        [], 1, Path("/nonexistent/audit"), "write-audit")
    finally:
        pp._write_session = original
    return captured.get("prompt", "")


# --------------------------------------------------------------------------
# 2. add-venue: reuse an existing profile, fuzzy-match, force override
# --------------------------------------------------------------------------
def _profile(store: Path, vid: str, label: str, journal: str) -> Path:
    base = json.loads((WS / "venue_profiles" / "generic.json").read_text(encoding="utf-8"))
    data = dict(base, id=vid, label=label, journals=[journal] if journal else [],
                journal_aliases=[], default_journal=journal,
                accepts_any_journal=not bool(journal))
    path = store / f"{vid}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_venue_keys() -> None:
    print("\n== venue matching: case/punctuation-blind, one edit ==")
    keys = {pp.venue_name_key(v) for v in (
        "FrontiersInGenetics", "frontiers_in_genetics", "Frontiers-in-Genetics",
        "Frontiers in Genetics", "  frontiers  in  genetics  ")}
    check("every case/punctuation spelling folds to one key",
          keys == {"frontiersingenetics"}, keys)
    check("a missing letter is one edit away",
          pp.venue_keys_within_one_edit("frontieringenetics", "frontiersingenetics"))
    check("a substituted letter is one edit away",
          pp.venue_keys_within_one_edit("frontiersingenetics", "frontiersingeneticz"))
    check("two edits are a different name",
          not pp.venue_keys_within_one_edit("frontiersingenetics", "frontiersgenomics"))
    check("a name with no ASCII letter/digit folds to nothing", pp.venue_name_key("生物") == "")


def test_matching_profiles() -> None:
    print("\n== existing-profile matching ==")
    store = scratch("fb1214_store_")
    _profile(store, "frontiers-in-genetics", "Frontiers in Genetics", "Frontiers in Genetics")
    for wanted in ("FrontiersInGenetics", "frontiers_in_genetics", "Frontiers-in-Genetics"):
        got = pp.matching_venue_profiles(wanted, extra_dirs=(store,))
        check(f"{wanted!r} matches {got[0]['id'] if got else None!r}",
              bool(got) and got[0]["id"] == "frontiers-in-genetics" and got[0]["exact"])
    got = pp.matching_venue_profiles("Frontier_In_Genetics", extra_dirs=(store,))
    check("a one-edit id spelling matches (Frontier_In_Genetics)",
          bool(got) and got[0]["id"] == "frontiers-in-genetics" and not got[0]["exact"],
          got)
    got = pp.matching_venue_profiles("some-other-journal", extra_dirs=(store,))
    check("an unrelated id does not match", got == [], got)
    got = pp.matching_venue_profiles("fig-alias", journal="FrontiersInGenetics",
                                     extra_dirs=(store,))
    check("a --journal spelling matches an existing profile",
          bool(got) and got[0]["id"] == "frontiers-in-genetics", got)
    # Short keys must match exactly: one edit on a 3-letter slug is another venue.
    short = scratch("fb1214_short_")
    _profile(short, "bmc", "BMC Biology", "BMC Biology")
    check("a 2-3 letter slug must match exactly",
          pp.matching_venue_profiles("bmj", extra_dirs=(short,)) == [])
    # A broken profile is not reusable: add-venue must be able to rewrite it.
    broken = scratch("fb1214_broken_")
    (broken / "frontiers-in-genetics.json").write_text("{not json", encoding="utf-8")
    check("an invalid matching file is not reused",
          pp.matching_venue_profiles("FrontiersInGenetics", extra_dirs=(broken,)) == [])


def _add_venue(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(PIPELINE), "add-venue", *args],
        capture_output=True, text=True, timeout=180, cwd=str(WS))


def test_add_venue_cli() -> None:
    print("\n== add-venue: reuse by default, --force-rebuild-profile overrides ==")
    store = scratch("fb1214_cli_")
    _profile(store, "frontiers-in-genetics", "Frontiers in Genetics", "Frontiers in Genetics")

    proc = _add_venue("FrontiersInGenetics", "--profiles-dir", str(store), "--agent", "manual")
    out = proc.stdout + proc.stderr
    check("a duplicate request exits 0", proc.returncode == 0, out[-300:])
    check("it names the existing profile and the id to select",
          "existing profile:" in out and "frontiers-in-genetics" in out, out[-600:])
    check("it says nothing was downloaded or rebuilt",
          "nothing was downloaded or rebuilt" in out)
    check("it does NOT stage an authoring session",
          not (store / ".add-venue").exists(), list(store.iterdir()))
    check("it leaves the existing profile untouched",
          json.loads((store / "frontiers-in-genetics.json").read_text(
              encoding="utf-8"))["id"] == "frontiers-in-genetics")

    proc = _add_venue("Frontier_In_Genetics", "--profiles-dir", str(store), "--agent", "manual")
    check("a one-edit spelling also reuses it",
          proc.returncode == 0 and "existing profile:" in (proc.stdout + proc.stderr))

    proc = _add_venue("frontiers-in-genetics", "--force-rebuild-profile",
                      "--profiles-dir", str(store), "--agent", "manual")
    staged = sorted((store / ".add-venue").glob("frontiers-in-genetics-*")) \
        if (store / ".add-venue").is_dir() else []
    check("--force-rebuild-profile stages a fresh authoring session",
          proc.returncode == 0 and len(staged) == 1
          and (staged[0] / "PROMPT.md").is_file(), (proc.stdout + proc.stderr)[-300:])

    fresh = scratch("fb1214_fresh_")
    proc = _add_venue("brand-new-journal", "--profiles-dir", str(fresh), "--agent", "manual")
    check("an unmatched venue still stages the authoring session",
          proc.returncode == 0 and (fresh / ".add-venue").is_dir())

    proc = subprocess.run([sys.executable, str(PIPELINE), "add-venue", "--help"],
                          capture_output=True, text=True, timeout=60, cwd=str(WS))
    check("the override is documented in --help",
          "--force-rebuild-profile" in (proc.stdout + proc.stderr))

    # A BUILT-IN profile is a profile this pipeline can see: reusing it must not
    # even create the store directory.
    builtin_store = scratch("fb1214_builtin_") / "store"
    proc = _add_venue("generic", "--profiles-dir", str(builtin_store), "--agent", "manual")
    check("reusing a built-in profile creates nothing",
          proc.returncode == 0 and not builtin_store.exists(),
          (proc.stdout + proc.stderr)[-300:])


# --------------------------------------------------------------------------
# 3. setup: fuzzy-match the shipped store, then build / postpone / force
# --------------------------------------------------------------------------
STUB = WS / ".paper_test" / "profile_build_stub.py"


def _setup_env() -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("PAPER_")}
    env["GENERIC_PROFILE"] = str(WS / "venue_profiles" / "generic.json")
    # A setup whose journal stays undecided asks the INFERENCE agent; point it
    # at a command that fails instantly so the fallback (profile default) is
    # exercised without a network session.
    env["PAPER_INFER_AGENT_CMD"] = '["/bin/false"]'
    return env


def _setup(tmp: Path, *args: str) -> subprocess.CompletedProcess:
    src = tmp / "src"
    if not src.is_dir():
        src.mkdir(parents=True)
        (src / "ms.md").write_text("# T\n\ntext\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(PIPELINE), "setup", "--source", str(src),
         "--root", str(tmp / "root"), "--rounds", "1", "--judges", "1", *args],
        capture_output=True, text=True, timeout=300, cwd=str(WS), env=_setup_env())


def _cfg(tmp: Path) -> dict:
    path = tmp / "root" / "pipeline_config.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def test_setup_shipped_match() -> None:
    print("\n== setup: fuzzy-match the shipped venue_profiles/ store ==")
    tmp = scratch("fb1214_set_match_")
    proc = _setup(tmp, "--venue", "FrontiersInImmunology")
    cfg = _cfg(tmp)
    check("a case/punctuation variant resolves to the shipped profile",
          proc.returncode == 0 and cfg.get("venue") == "frontiers-in-immunology"
          and cfg.get("venue_source") == "shipped-profile-match",
          (proc.stdout + proc.stderr)[-300:])
    check("the matched JSON is copied into the new root",
          (tmp / "root" / "venue_profiles" / "frontiers-in-immunology.json").is_file())
    check("its journal/article-type defaults are applied",
          cfg.get("journal") == "Frontiers in Immunology"
          and cfg.get("article_type") == "original-research", cfg)

    tmp = scratch("fb1214_set_ambig_")
    # 'example-journal' and 'generic' are unrelated; an unrelated id must not
    # match, but --no-build-profile keeps the test offline and fast.
    proc = _setup(tmp, "--venue", "totally-new-venue", "--no-build-profile")
    cfg = _cfg(tmp)
    check("an unmatched request is recorded as pending, not guessed",
          proc.returncode == 0
          and (cfg.get("venue_pending") or {}).get("id") == "totally-new-venue"
          and cfg.get("venue_source") == "pending-build", cfg.get("venue_pending"))


def test_setup_build_and_postpone() -> None:
    print("\n== setup: build the profile, or postpone it to run ==")
    agent = json.dumps([sys.executable, str(STUB),
                        str(WS / "venue_profiles" / "generic.json")])
    tmp = scratch("fb1214_set_build_")
    proc = _setup(tmp, "--venue", "scientific-reports", "--profile-agent-cmd", agent)
    cfg = _cfg(tmp)
    check("no match -> setup authors the JSON profile",
          proc.returncode == 0 and cfg.get("venue") == "scientific-reports"
          and cfg.get("venue_source") == "setup-build", (proc.stdout + proc.stderr)[-500:])
    check("the built profile lands in the root and in the snapshot",
          (tmp / "root" / "venue_profiles" / "scientific-reports.json").is_file()
          and (cfg.get("venue_profile") or {}).get("label") == "Scientific Reports", cfg)
    check("the built profile's default journal is used",
          cfg.get("journal") == "Scientific Reports", cfg.get("journal"))

    tmp = scratch("fb1214_set_force_")
    proc = _setup(tmp, "--venue", "Frontier_In_Immunology",
                  "--force-rebuild-profile", "--profile-agent-cmd", agent)
    cfg = _cfg(tmp)
    check("--force-rebuild-profile rebuilds the MATCHED id",
          proc.returncode == 0 and cfg.get("venue") == "frontiers-in-immunology"
          and cfg.get("venue_source") == "setup-build",
          (proc.stdout + proc.stderr)[-400:])
    check("the forced rebuild installs the authored bytes",
          (tmp / "root" / "venue_profiles" / "frontiers-in-immunology.json").is_file()
          and (cfg.get("venue_profile") or {}).get("label") == "Scientific Reports", cfg)

    tmp = scratch("fb1214_set_defer_")
    proc = _setup(tmp, "--venue", "scientific-reports", "--no-build-profile")
    cfg = _cfg(tmp)
    check("--no-build-profile postpones without authoring anything",
          proc.returncode == 0 and (cfg.get("venue_pending") or {}).get("id")
          == "scientific-reports"
          and not (tmp / "root" / "venue_profiles" / "scientific-reports.json").exists(),
          (proc.stdout + proc.stderr)[-300:])
    # run/run-decide call this before the first stage.
    ctx = pp.Ctx(tmp / "root")
    ctx.load(allow_legacy_pristine=True)
    pp._ensure_pending_venue_built(ctx, SimpleNamespace(
        profile_agent_cmd=agent, profile_timeout=60))
    check("run-time build installs the profile and clears the pending record",
          not ctx.cfg.get("venue_pending") and ctx.cfg.get("venue_source") == "run-build"
          and (tmp / "root" / "venue_profiles" / "scientific-reports.json").is_file(),
          ctx.cfg.get("venue_pending"))
    # This root did NOT pass --tolerate-author-tokens, so the decision must
    # NOT claim an author-placeholder gap. (The ON case is asserted in
    # test_author_placeholder below; this check used to be `... or True` and
    # could never fail.)
    check("no author-placeholder gap is recorded when the tolerance is off",
          not any("placeholder" in g for g in pp.named_gaps(ctx)),
          pp.named_gaps(ctx))


def test_author_placeholder() -> None:
    print("\n== author placeholder: fill author-only items and pass ==")
    tmp = scratch("fb1214_ph_on_")
    proc = _setup(tmp, "--venue", "generic", "--tolerate-author-tokens")
    cfg = _cfg(tmp)
    check("`--author-placeholder` uses the AUTHOR_TO_COMPLETE default",
          proc.returncode == 0 and cfg.get("author_tokens") == ["AUTHOR_TO_COMPLETE", "AUTHOR-TO-COMPLETE",
                                                  "[AUTHOR TO COMPLETE", "not-yet-filled", "still_missing"],
          (proc.stdout + proc.stderr)[-300:])
    _ctx = pp.Ctx(tmp / "root")
    _ctx.load(allow_legacy_pristine=True)
    check("the decision records the placeholder as a named gap",
          any("AUTHOR_TO_COMPLETE" in g for g in pp.named_gaps(_ctx)))

    tmp = scratch("fb1214_ph_custom_")
    proc = _setup(tmp, "--venue", "generic", "--tolerate-author-tokens", "TODO_AUTHOR")
    check("a custom dummy string is recorded verbatim",
          proc.returncode == 0 and _cfg(tmp).get("author_tokens") == ["TODO_AUTHOR"])

    tmp = scratch("fb1214_ph_off_")
    proc = _setup(tmp, "--venue", "generic", "--tolerate-author-tokens", "")
    _off = pp.Ctx(tmp / "root")
    _off.load(allow_legacy_pristine=True)
    check("an EMPTY dummy turns the mode off (strict refusal path)",
          proc.returncode == 0 and not _cfg(tmp).get("author_tokens")
          and not any("placeholder" in g for g in pp.named_gaps(_off)))

    tmp = scratch("fb1214_ph_empty_item_")
    proc = _setup(tmp, "--venue", "generic", "--tolerate-author-tokens", " , ")
    check("an all-empty token list is refused as a usage error",
          proc.returncode == 2 and "at least one printable token" in (proc.stdout + proc.stderr),
          (proc.stdout + proc.stderr)[-200:])

    # The audit/repair prompt carries the ACCEPTANCE rule for the configured
    # string (this is what lets the stage pass instead of blocking).
    root = scratch("fb1214_ph_prompt_")
    (root / "pipeline_config.json").write_text(
        json.dumps({"venue": "generic", "author_tokens": ["AUTHOR_TO_COMPLETE"]}),
        encoding="utf-8")
    (root / "non-revised").mkdir()
    sb = root / "runs" / "x"
    sb.mkdir(parents=True)
    captured = {}
    original = pp._write_session

    def fake(session, parent, cmd, timeout, prompt, stage, prepare, check, *,
             selected=None):
        captured["prompt"] = prompt
        return ([], []), {"attempt": 1}

    pp._write_session = fake
    try:
        pp._write_audit(sb, {"kind": "template-rewrite"}, sb / "a", [], 1,
                        root / "q" / "audit", "write-audit",
                        author_tokens=pp._author_tokens_in_root(sb))
    finally:
        pp._write_session = original
    prompt = captured.get("prompt", "")
    check("the write-audit prompt accepts the exact configured string",
          "OPERATOR-CONFIGURED AUTHOR MARKERS" in prompt
          and "AUTHOR_TO_COMPLETE" in prompt
          and "never fail a stage for it" in prompt)
    check("the placeholder rule is read from the root's config, not the sandbox",
          pp._author_tokens_in_root(sb) == ["AUTHOR_TO_COMPLETE"])


def main() -> int:
    test_repair_quotes()
    test_venue_keys()
    test_matching_profiles()
    test_add_venue_cli()
    test_setup_shipped_match()
    test_setup_build_and_postpone()
    test_author_placeholder()
    for tmp in TMPDIRS:
        pp.rmtree_force(tmp)
    if FAILS:
        print(f"\n{len(FAILS)} check(s) FAILED: {', '.join(FAILS)}")
        return 1
    print("\nchecks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
