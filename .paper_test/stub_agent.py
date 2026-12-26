#!/usr/bin/env python3
"""Deterministic stub agent for the paper_refine_pipeline end-to-end validation."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def stub_discovery_x_findings() -> list:
    """One well-shaped X-* finding when PAPER_STUB_DISCOVERY_X is set.

    The default stub round writes an EMPTY discovery list (most suites do not
    exercise the discovery parity); the parity e2e sets the variable so the
    whole chain -- audit disposition, revision ledger, integration ledger
    reconciliation -- runs against a real X id (the judge's OWN discovery pass
    is independent of this list).
    """
    if not os.environ.get("PAPER_STUB_DISCOVERY_X"):
        return []
    return [{"id": "X-001", "location": "base/manuscript-o.md:2", "category": 2,
             "check": "convention applied unevenly", "severity": "Minor",
             "evidence": "stub: one convention, applied in one place and not another",
             "explanation": "stub discovery finding for the parity contract",
             "status": "resolvable"}]


def frozen_finding_rows(review: Path) -> list:
    """Every finding row a compliant session must consume: F-* AND X-*.

    The revision and audit stages read `guided_review/findings.json` PLUS the
    discovery round's `guided_review/round2/findings_extra.json` (paper-revise merges
    both namespaces). A stub that reads only findings.json silently drops the
    X-* list -- exactly the inconsistency the pipeline's contracts check for.
    """
    rows, seen = [], set()
    for rel in ("findings.json", "round2/findings_extra.json"):
        p = review / rel
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found = doc.get("findings") if isinstance(doc, dict) else doc
        for row in (found or ()):
            if not isinstance(row, dict):
                continue
            fid = row.get("id")
            if fid and fid not in seen:
                seen.add(fid)
                rows.append(row)
    return rows


def discovery_ids(sb: Path) -> list:
    """The X-* ids of the round's frozen discovery seed (`frozen_discovery/`)."""
    p = sb / "frozen_discovery" / "findings_extra.json"
    if not p.is_file():
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found = doc.get("findings") if isinstance(doc, dict) else []
    out = []
    for row in (found or ()):
        fid = str((row or {}).get("id") or "").strip() if isinstance(row, dict) else ""
        if re.match(r"^X-\d+$", fid) and fid not in out:
            out.append(fid)
    return out


def np_aux(path: Path) -> bool:
    """Mirror the pipeline's auxiliary-name rule for this stub (keep in step with
    paper_refine_pipeline.TRACKING_AUX_NAME_RE): *.tracking-<token>.<ext> and its
    *.logging-<token>.<ext> fallback, with <token> naming the baseline. <ext>
    covers docx/tex/bib plus the compiled .pdf of a tracking .tex root."""
    return re.search(r"\.(?:tracking|logging)-(?:original|winner[0-9]+|a[0-9]+r?|i[0-9]+|w(?:struct|sent)[0-9]+)"
                     r"\.(?:docx|tex|bib|pdf)$", path.name, re.IGNORECASE) is not None


def digest_tree(d: Path) -> str:
    h = hashlib.sha256()
    if not d.is_dir():
        return ""
    for p in sorted(d.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(d).as_posix().encode())
            h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def copy_corpus(src: Path, dst: Path, increment_tokens: bool, extra_line: str = ""):
    """Copy a package; `increment_tokens=True` simulates the LEGACY rename
    convention (a suffix letter/digit bumped one step). Real agents no longer
    increment version tokens -- basenames are kept -- but the pipeline still
    tolerates legacy increments, and these fixtures keep that path covered."""
    dst.mkdir(parents=True, exist_ok=True)

    def target_name(name: str) -> str:
        if not increment_tokens:
            return name
        stem, suffix = Path(name).stem, Path(name).suffix
        m = re.match(r"^(.*[-_])([A-Za-z])$", stem)
        if m:
            return f"{m.group(1)}{chr(ord(m.group(2)) + 1)}{suffix}"
        m = re.match(r"^(.*[-_]v?)(\d+)$", stem)
        if m:
            return f"{m.group(1)}{int(m.group(2)) + 1}{suffix}"
        return name

    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        new_rel = Path(*[target_name(part) for part in rel.parts])
        out = dst / new_rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if p.suffix.lower() in (".md", ".txt", ".tex", ".bib") and extra_line:
            text = p.read_text(encoding="utf-8", errors="replace")
            out.write_text(text + extra_line, encoding="utf-8")
        else:
            shutil.copy2(p, out)


def write_json(p: Path, obj) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, indent=2), encoding="utf-8")


def write_docx(p: Path, text: str) -> None:
    import zipfile
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    doc = (f'<?xml version="1.0" encoding="UTF-8"?><w:document {ns}><w:body>'
           f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>')
    p.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(p, "w") as z:
        # A FIXED zip timestamp: the stub must be byte-deterministic, or every
        # artifact it writes differs between two runs (zipfile stamps the
        # current local time by default) and a corpus digest cannot be compared
        # across roots.
        for name, data in (("[Content_Types].xml",
                            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.'
                            'org/package/2006/content-types"/>'),
                           ("word/document.xml", doc)):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o600 << 16
            z.writestr(info, data)


def split_table_cells(text: str) -> list:
    """Split one table line on its UNESCAPED pipes, KEEPING `\\|` inside a cell.

    The pipeline escapes a literal pipe in a cell as `\\|` (figure captions carry
    them: "Figure 1 \\| A legend here."), so a plain `str.split("|")` shifts every
    later cell. That is exactly how the stub used to leave a seeded row
    undisposed: the shift made the row look filled at the disposition index.
    Escapes are kept verbatim (this reads for read-modify-write).
    """
    cells, cur, i = [], [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            cur.append(ch)
            cur.append(text[i + 1])
            i += 2
            continue
        if ch == "|":
            cells.append("".join(cur))
            cur = []
            i += 1
            continue
        cur.append(ch)
        i += 1
    cells.append("".join(cur))
    return [c.strip() for c in cells]


def table_cells(line: str) -> list:
    """The cells of one `| ... |` line, without its two delimiter pipes."""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    # A trailing `|` is a delimiter only when an EVEN run of backslashes
    # precedes it: `a\\` encodes one literal backslash, so the closing pipe
    # still delimits (NO01). The old odd/even-blind suffix test dropped the
    # pipe and produced an extra empty cell.
    if s.endswith("|"):
        _bs = 0
        _i = len(s) - 2
        while _i >= 0 and s[_i] == "\\":
            _bs += 1
            _i -= 1
        if _bs % 2 == 0:
            s = s[:-1]
    return split_table_cells(s)


def fill_seeded_tables(dirp: Path) -> None:
    """Fill the seeded decision tables the way the strict policy expects.

    The pipeline seeds one row per code-side finding with EMPTY disposition
    cells and an OUTLINE whose `summary` cells are empty. `--strict-artifacts`
    (on by default now) fails a run whose tables are left that way -- one
    blanket sentence across many rows is the exact failure the policy exists
    for -- so the stub fills each row with a RULE-SPECIFIC (here: rule-naming,
    row-numbered) reason, and writes generated OUTLINE summaries that are not
    echoes of the first sentence.
    """
    if not dirp.is_dir():
        return
    for p in sorted(dirp.glob("*.md")):
        try:
            lines = p.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        filled, changed_any = list(lines), False
        i = 0
        while i < len(lines):
            if not lines[i].strip().startswith("|"):
                i += 1
                continue
            start = i
            while i < len(lines) and lines[i].strip().startswith("|"):
                i += 1
            raw = lines[start:i]
            # Each table block is read against ITS OWN header. M30 seeds three
            # tables with different columns; the old single-header walk read the
            # later blocks positionally against table A and mis-filled them.
            header = [c.lower() for c in table_cells(raw[0])]
            if not header:
                continue

            def cell(cells, key, default=""):
                k = header.index(key) if key in header else None
                return cells[k] if k is not None and k < len(cells) else default

            for j in range(start + 1, i):
                cells = table_cells(lines[j])
                if all("-" in c and set(c) <= set("-: ") for c in cells):
                    continue
                if len(cells) < len(header):
                    cells += [""] * (len(header) - len(cells))
                elif len(cells) > len(header):
                    # A wider row would shift the disposition index: trim stray
                    # empty cells first, then read positionally like the pipeline.
                    while len(cells) > len(header) and not cells[0]:
                        cells = cells[1:]
                    while len(cells) > len(header) and not cells[-1]:
                        cells = cells[:-1]
                row_no = j - start
                rule = cell(cells, "rule")
                # The reason must satisfy the pipeline's own deletion-audit
                # vocabulary: `OK — <why no fact is lost>` needs BOTH a claim
                # that nothing was lost and a named location (F041), so a bare
                # "reviewed against its own bar" is not a closure the product
                # accepts. Name the row as the location and state the claim.
                reason = (f"OK — {rule or 'row ' + str(row_no)}: the content survives in "
                          f"the merged text ({p.stem} row {row_no})")
                changed = False
                for k, key in enumerate(header):
                    if k >= len(cells):
                        break
                    if key in ("disposition", "resolution") and not cells[k]:
                        cells[k] = reason
                        changed = True
                    elif key == "summary" and not cells[k]:
                        heading = cell(cells, "heading") or "the section"
                        cells[k] = (f"stub summary {row_no}: the paragraph's claim under "
                                    f"{heading}")
                        changed = True
                    elif key in ("decision", "authoritative term") and not cells[k]:
                        cells[k] = f"stub decision {row_no}: one meaning, used consistently"
                        changed = True
                if changed:
                    filled[j] = "| " + " | ".join(cells) + " |"
                    changed_any = True
        if changed_any:
            p.write_text("\n".join(filled) + "\n", encoding="utf-8")


# The round-3 formatting-and-writing scope: these ids are NOT run, and the
# coverage row must say so (a "clean" disposition would claim a sweep the round
# never performed). Everything else keeps its normal disposition.
SCOPED_OUT_IDS = ("M2", "M4", "M5", "M13", "M14", "M15", "M16", "M21", "M22", "M23",
                  "M25", "M27", "M28", "M29", "M30", "J1", "J2", "J4")


def do_review(sb: Path, name: str, round_no: int) -> int:
    out = sb / "guided_review"
    (out / "artifacts").mkdir(parents=True, exist_ok=True)
    (out / "round2").mkdir(parents=True, exist_ok=True)
    scoped = "FORMATTING AND WRITING ONLY" in (
        (sb / "PROMPT.md").read_text(encoding="utf-8") if (sb / "PROMPT.md").is_file() else "")
    findings = [{"id": "F-001", "location": "base/manuscript-o.md",
                 "category": 0, "check": "M1", "severity": "Minor",
                 "evidence": "stub", "explanation": "stub",
                 "status": "resolvable"}]
    nid = 2
    # Journal modes 1-2: the review must reconcile the decision letter's concern
    # ledger (a stub of the real session's job).
    reconciled = []
    concerns_doc = sb / "concerns" / "JF_concerns.json"
    if concerns_doc.is_file():
        try:
            rows = (json.loads(concerns_doc.read_text(encoding="utf-8")) or {}).get("concerns") or []
        except (OSError, ValueError):
            rows = []
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                continue
            cid = str(row.get("id") or f"C{i}")
            fid = f"JF-{i:03d}"
            findings.append({"id": fid, "location": "base", "category": 0, "check": "JF",
                             "severity": "Major",
                             "evidence": str(row.get("quote") or "stub"),
                             "explanation": f"stub concern {cid}", "status": "resolvable",
                             "concern": cid})
            reconciled.append({"id": cid, "status": "finding", "finding": fid,
                               "location": "base",
                               "rationale": "stub: filed as a JF finding"})
    prior = sb / "prior_round" / "findings.json"
    if prior.is_file():
        pj = json.loads(prior.read_text(encoding="utf-8"))
        for pf in pj.get("findings") or []:
            findings.append({"id": f"F-{nid:03d}", "location": str(pf.get("location") or "base"),
                             "category": int(pf.get("category") or 0),
                             "check": str(pf.get("check") or "M1"),
                             "severity": str(pf.get("severity") or "Minor"),
                             "evidence": str(pf.get("evidence") or ""),
                             "explanation": f"carried over from {pf.get('id')} (stub re-check)",
                             "status": "resolvable"})
            nid += 1
    write_json(out / "findings.json", {
        "submission_dir": "./base", "guidelines_source": "stub",
        "findings": findings,
        "artifacts": {"M1_acronyms": []},
        "coverage": ([{"check": c,
                       "disposition": ("out of scope -- this round's review is the "
                                       "formatting-and-writing-only pass" if scoped and c in
                                       SCOPED_OUT_IDS else "clean -- basis: stub artifact"),
                       "detail": "stub"}
                      for c in [f"M{i}" for i in range(1, 18)] + [f"J{i}" for i in range(1, 5)]]
                     + [{"check": "M19",
                         "disposition": "0 findings -- abstract/main text within the relaxed caps",
                         "detail": "stub"}]
                     + [{"check": "M18",
                         "disposition": ("clean -- basis: legend lengths recorded (no cap "
                                         "configured in the stub)"),
                         "detail": "stub"}]
                     + [{"check": "M20",
                         "disposition": "0 findings -- code-side formatting rows disposed",
                         "detail": "stub: guided_review/work/FORMAT_SCAN.json audited"}]
                     + [{"check": c,
                         "disposition": ("out of scope -- this round's review is the "
                                         "formatting-and-writing-only pass" if scoped and c in
                                         SCOPED_OUT_IDS else f"clean -- basis: stub {c} artifact"),
                         "detail": "stub"}
                        for c in ("M21", "M22", "M23", "M24",
                                  "M25", "M26", "M27", "M28", "M29", "M30",
                                  "M31", "M32", "M33", "M34", "M35", "M36", "J5")])})
    (out / "findings.md").write_text("# findings (stub)\n\nsummary: stub\n", encoding="utf-8")
    if reconciled:
        write_json(out / "concerns_reconciled.json", {"rows": reconciled})
    (out / "artifacts" / "M1_acronyms.md").write_text("| row |\n|---|\n", encoding="utf-8")
    # The rewrite-parity artifacts, the source-hierarchy reconciliation and the
    # architecture table are part of the review contract (M25-M30 + J5): a sweep
    # with no artifact proves nothing.
    for fname, cid in (("M3_display_items.md", "M3"),
                       ("M4_numbers.md", "M4"),
                       ("M5_mandatory.md", "M5"),
                       ("M6_hygiene.md", "M6"),
                       ("M7_crossrefs.md", "M7"),
                       ("M9_files.md", "M9"),
                       ("M10_ref_format.md", "M10"),
                       ("M11_si.md", "M11"),
                       ("M12_authors.md", "M12"),
                       ("M13_reporting.md", "M13"),
                       ("M14_metadata.md", "M14"),
                       ("M15_totals.md", "M15"),
                       ("M16_abstract_trace.md", "M16"),
                       ("M17_anomalies.md", "M17"),
                       ("M21_correspondence.md", "M21"),
                       ("M22_availability.md", "M22"),
                       ("M23_supp_parity.md", "M23"),
                       ("M25_artwork_parity.md", "M25"),
                       ("M26_conventions.md", "M26"),
                       ("M27_evidence_coverage.md", "M27"),
                       ("M28_symmetry.md", "M28"),
                       ("M29_caption_schema.md", "M29"),
                       # M30 keeps its THREE-table code-side seed: the seeded-
                       # row gate pins each table, and a generic one-row stub
                       # table would be a deleted seed, not a disposed one.
                       ("M31_artwork_legend.md", "M31"),
                       ("M32_statistics.md", "M32"),
                       ("M33_availability.md", "M33"),
                       ("M34_source_data_coverage.md", "M34"),
                       ("M35_disclosures.md", "M35"),
                       ("M36_zotero_parity.md", "M36"),
                       ("M2_references.md", "M2"),
                       ("M2_citations.md", "M2")):
        target = out / "artifacts" / fname
        if target.is_file():
            # A seeded decision artifact is DISPOSED in place by
            # `fill_seeded_tables` below. Replacing its header and rows with a
            # generic table DELETES the code-seeded rows the C012 row pin
            # requires (M2_references is seeded from the base's own DOIs).
            continue
        target.write_text(
            f"# {cid} (stub)\n\n| row | disposition |\n|---|---|\n"
            f"| stub | OK - stub: {fname} row 1 is inside its bar |\n", encoding="utf-8")
    (out / "ARCHITECTURE.md").write_text(
        "# J5 - architecture & rewrite-class pass (stub)\n\n"
        "| document | section | paragraphs | current structure | reader cost | "
        "proposed reorganization | class | severity | disposition |\n"
        "|---|---|---|---|---|---|---|---|---|\n"
        "| base | all | 1 | stub | none | none | writing | Minor | "
        "OK - stub: no scope needs work |\n", encoding="utf-8")
    # M19 is a SEEDED table (one row per code-side length measurement). Do not
    # replace it with a generic two-row table: `fill_seeded_tables` disposes the
    # seeded rows, and the C012 pin requires every one of them to remain.
    (out / "artifacts" / "VIS_visual.md").write_text(
        "# visual inspection (stub)\n\nstub: pages NOT visually verified (no renderer used); "
        "the rendering step is handed to the author\n",
        encoding="utf-8")
    # The discovery round D0-D5: the stub mirrors a *thorough* round, because
    # the pipeline now verifies the phase's deliverables as a contract (>=25
    # gap rows each COVERED/UNCOVERED, a probe or recorded limitation per
    # uncovered row, one executed disposition per probe, sweeps.md-shaped
    # proposals from M37 or an explicit no-proposal statement, and a summary
    # with the counts and honest limits).
    r2 = out / "round2"
    (r2 / "known_index.md").write_text(
        "# D0 - dedup base (stub)\n\n## KNOWN-CLASSES\n\n"
        + " ".join(f"M{i}" for i in range(1, 37)) + " J1 J2 J3 J4 J5\n\n"
        "## KNOWN-INSTANCES\n\n(none: this stub round carries no prior findings)\n",
        encoding="utf-8")
    (r2 / "gap_table.md").write_text(
        "# D1 - gap table (stub)\n\n| # | issue class | coverage |\n|---|---|---|\n"
        + "\n".join(f"| {i} | stub class question {i} | "
                    + ("COVERED (M1)" if i <= 23 else "UNCOVERED") + " |"
                    for i in range(1, 26))
        + "\n", encoding="utf-8")
    (r2 / "probes.md").write_text(
        "# D2 - probes (stub)\n\n| probe id | gap row | question | evidence | status |\n"
        "|---|---|---|---|---|\n"
        "| P2-001 | 24 | stub probe one | base/ | executed |\n"
        "| P2-002 | 25 | stub probe two | base/ | executed |\n", encoding="utf-8")
    (r2 / "probe_results.md").write_text(
        "# D3 - probe results (stub)\n\n| probe id | disposition |\n|---|---|\n"
        "| P2-001 | executed - no anomalies - checked: base/ (stub) |\n"
        "| P2-002 | executed - no anomalies - checked: base/ (stub) |\n", encoding="utf-8")
    xfindings = stub_discovery_x_findings()
    write_json(r2 / "findings_extra.json", {"findings": xfindings, "coverage": []})
    (r2 / "findings_extra.md").write_text(
        "# D4 - extra findings (stub)\n"
        + "".join(f"\n- {f['id']}: {f['explanation']}\n" for f in xfindings),
        encoding="utf-8")
    (r2 / "new_sweeps.md").write_text(
        "# D5 - new-sweep proposals (stub)\n\nNo new sweep proposals this round: the stub "
        "corpus is one synthetic file, so no class recurred that a probe caught by accident.\n",
        encoding="utf-8")
    (r2 / "round2_summary.md").write_text(
        "# Round-2 summary (stub)\n\nGap rows: 25 (23 covered, 2 uncovered). Probes: 2 executed "
        f"(2 clean, 0 findings, 0 unable). X-findings: {len(xfindings)}"
        + (f" ({xfindings[0]['id']})" if xfindings else " (none)") + ". Proposed sweeps: none. "
        "Manual verification: none.\n\nHonest limits: this round could not exercise a real "
        "corpus (stub).\n", encoding="utf-8")
    fill_seeded_tables(out / "artifacts")
    write_json(sb / "_pipeline_done.json", {
        "stage": "guided_review", "run_id": name, "round": round_no, "status": "complete",
        "error": None, "summary": {"findings_total": 1, "critical_found": 0,
                                   "major_found": 0, "minor_found": 1}})
    return 0


def _stub_concerns(sb: Path) -> list:
    """Deterministic concern rows from feedback/text/ + feedback/llm/text/."""
    texts = []
    for tdir, author in ((sb / "feedback" / "text", "Reviewer 1"),
                         (sb / "feedback" / "llm" / "text", "LLM review (pre-filtered)")):
        if tdir.is_dir():
            for p in sorted(tdir.glob("*.txt")):
                texts.append((author, p.name,
                              p.read_text(encoding="utf-8", errors="replace")))
    # A to-fix concern must name a location in the CURRENT base/: an empty
    # location is now reported by the concern audit (F15), so the stub must
    # produce a compliant row like a real session. Pick a real base file, with
    # a stable fallback for a fixture that carries none.
    base_dir = sb / "base"
    base_file = "submit-manuscript.md"
    try:
        for candidate in sorted(base_dir.iterdir()):
            if candidate.is_file():
                base_file = candidate.name
                break
    except OSError:
        pass
    rows = []
    for author, fname, text in texts:
        for para in re.split(r"\n\s*\n", text):
            block = " ".join(para.split())
            if len(block) < 30:
                continue
            rows.append({"id": f"C{len(rows) + 1}", "source": fname,
                         "author": author, "quote": block[:200],
                         "summary": "stub concern", "action": "text",
                         "manuscript_location": f"{base_file}:1",
                         "disposition": "to-fix", "evidence_needed": ""})
    return rows


def _write_seed_coverage(sb: Path, rows: list) -> None:
    """The seed-block coverage table a real concerns session must also write."""
    import json as _json
    seed_path = sb / "feedback" / "CONCERN_SEED.json"
    if not seed_path.is_file():
        return
    try:
        seed = _json.loads(seed_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    ids = [str(c.get("seed_id")) for c in (seed.get("candidates") or [])
           if isinstance(c, dict) and c.get("seed_id")]
    if not ids:
        return
    concern_ids = ", ".join(str(r.get("id")) for r in rows) or "—"
    lines = ["| seed id | concern ids | disposition |", "|---|---|---|"]
    for sid in ids:
        lines.append(f"| {sid} | {concern_ids} | enumerated — stub maps every block |")
    out = sb / "concerns"
    out.mkdir(parents=True, exist_ok=True)
    (out / "SEED_COVERAGE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def do_feedback(sb: Path, name: str, round_no: int) -> int:
    """Stub of the journal feedback enumeration (modes 1-2)."""
    rows = _stub_concerns(sb)
    out = sb / "concerns"
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "JF_concerns.json",
               {"journal_from": "stub-journal", "target_journal": "stub-target",
                "mode": "stub", "source_files": ["stub"], "concerns": rows})
    (out / "JF_concerns.md").write_text(
        "| id | source | author | action | disposition | quote | summary | location |\n"
        "|---|---|---|---|---|---|---|---|\n"
        + "\n".join(f"| {r['id']} | {r['source']} | {r['author']} | {r['action']} | "
                    f"{r['disposition']} | {r['quote']} | {r['summary']} | — |" for r in rows)
        + "\n", encoding="utf-8")
    _write_seed_coverage(sb, rows)
    write_json(sb / "_pipeline_done.json", {
        "stage": "feedback", "run_id": name, "round": round_no, "status": "complete",
        "error": None, "summary": {"concerns": len(rows)}})
    return 0


def do_concerns(sb: Path, name: str, round_no: int) -> int:
    """Stub of the scoped concern reconciliation (modes 3-4)."""
    rows = _stub_concerns(sb)
    out = sb / "concerns"
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "JF_concerns.json",
               {"journal_from": "stub-journal", "target_journal": "stub-target",
                "mode": "stub", "source_files": ["stub"], "concerns": rows})
    (out / "JF_concerns.md").write_text(
        "| id | source | author | action | disposition | quote | summary | location |\n"
        "|---|---|---|---|---|---|---|---|\n"
        + "\n".join(f"| {r['id']} | {r['source']} | {r['author']} | {r['action']} | "
                    f"{r['disposition']} | {r['quote']} | {r['summary']} | — |" for r in rows)
        + "\n", encoding="utf-8")
    _write_seed_coverage(sb, rows)
    rev = sb / "guided_review"
    (rev / "artifacts").mkdir(parents=True, exist_ok=True)
    findings = [{"id": r["id"], "location": "base", "category": 0, "check": "JF",
                 "severity": "Major", "evidence": r["quote"],
                 "explanation": f"stub: answer concern {r['id']}",
                 "status": "resolvable", "concern": r["id"]} for r in rows]
    coverage = [{
        "check": "scope",
        "disposition": ("the scoped review covers only the admitted concerns; "
                        "gap: style, figure quality and citation formatting are outside "
                        "the ledger"),
        "detail": "stub"}]
    if (sb / "feedback" / "llm").is_dir():
        coverage.append({
            "check": "LLM-pre-filter",
            "disposition": ("the upstream LLM pre-filter dropped duplicate style nits; "
                            "gap: duplicates and house-style variants"),
            "detail": "stub"})
    write_json(rev / "findings.json", {"submission_dir": "./base",
                                       "guidelines_source": "stub",
                                       "findings": findings, "coverage": coverage})
    (rev / "findings.md").write_text("# findings (stub journal)\n", encoding="utf-8")
    (rev / "artifacts" / "JF_concerns.md").write_text(
        "# JF_concerns (stub)\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "concerns", "run_id": name, "round": round_no, "status": "complete",
        "error": None, "summary": {"concerns": len(rows)}})
    return 0


def _stub_concern_rows(sb: Path) -> list:
    doc = sb / "concerns" / "JF_concerns.json"
    if not doc.is_file():
        return []
    return (json.loads(doc.read_text(encoding="utf-8")) or {}).get("concerns") or []


def _stub_human_feedback_names(sb: Path) -> list:
    d = sb / "feedback" / "files"
    return sorted(p.name for p in d.iterdir() if p.is_file()) if d.is_dir() else []


def do_concern_audit(sb: Path, name: str, round_no: int) -> int:
    """Stub: confirm every generated concern, unless PAPER_STUB_CONCERN_AUDIT_DROP
    names ids to mark `dropped` (a non-demand)."""
    rows = _stub_concern_rows(sb)
    drop = {x.strip() for x in (os.environ.get("PAPER_STUB_CONCERN_AUDIT_DROP") or "").split(",")
            if x.strip()}
    out = sb / "concern_audit"
    out.mkdir(parents=True, exist_ok=True)
    coverage = [{"file": f, "examined": 1,
                 "defects": sum(1 for r in rows if r["id"] in drop),
                 "note": "stub: read the staged human feedback file"} for f in
                _stub_human_feedback_names(sb)]
    audit = {"round": round_no,
             "rows": ([{"id": r["id"], "verdict": "dropped",
                        "defects": [{"type": "not-a-demand",
                                     "wrong": str(r.get("quote") or "")[:120],
                                     "correct": "",
                                     "basis": "stub: the quoted sentence is not a reviewer "
                                              "demand (closing thanks/background)"}],
                        "reason": "stub: the quoted sentence is not a reviewer demand",
                        "evidence": "stub: re-read the quote in its human feedback file"}
                       if r["id"] in drop else
                       {"id": r["id"], "verdict": "confirmed", "defects": [],
                        "reason": "stub: the concern is a human reviewer's demand and the "
                                  "quote/source/disposition/finding mapping check out",
                        "evidence": "stub: re-read the ledger row and its human feedback file"}
                       for r in rows]),
             "coverage": coverage,
             "notes": "stub: %d dropped" % sum(1 for r in rows if r["id"] in drop)}
    write_json(out / "CONCERN_AUDIT.json", audit)
    (out / "CONCERN_AUDIT.md").write_text("# concern audit (stub)\n", encoding="utf-8")
    (out / "coverage.md").write_text("# coverage (stub)\n", encoding="utf-8")
    (out / "UNRESOLVED.md").write_text("none\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "concern_audit", "run_id": name, "round": round_no,
        "status": "complete", "error": None,
        "confirmed": len(rows), "defective": 0, "dropped": 0})
    return 0


def do_concern_repair(sb: Path, name: str, round_no: int) -> int:
    """Stub: confirm every audit row. A confirmed drop removes the concern and its
    finding, and rewrites SEED_COVERAGE; PAPER_STUB_CONCERN_REPAIR_REJECT names a
    drop the repair rejects (the concern stays)."""
    audit_doc = sb / "concern_audit" / "CONCERN_AUDIT.json"
    audit = json.loads(audit_doc.read_text(encoding="utf-8")) if audit_doc.is_file() else {}
    reject = {x.strip() for x in (os.environ.get("PAPER_STUB_CONCERN_REPAIR_REJECT") or "")
              .split(",") if x.strip()}
    rows, dropped = [], set()
    for row in (audit.get("rows") or []):
        cid = row.get("id")
        if row.get("verdict") == "dropped" and cid not in reject:
            dropped.add(cid)
            rows.append({"id": cid, "audit_verdict": "dropped", "verdict": "confirmed",
                         "action": "dropped",
                         "reason": "stub: the audit's drop reproduces against the feedback",
                         "evidence": "stub: re-opened the concern row and its human source"})
        elif row.get("verdict") == "dropped":
            rows.append({"id": cid, "audit_verdict": "dropped", "verdict": "rejected",
                         "action": "kept",
                         "reason": "stub: the concern is a human demand; the drop is rejected",
                         "evidence": "stub: re-opened the quote in the human feedback"})
        else:
            rows.append({"id": cid, "audit_verdict": row.get("verdict"),
                         "verdict": "confirmed", "action": "no-change",
                         "reason": "stub: the audit row reproduces against the ledger and feedback",
                         "evidence": "stub: re-opened the concern row and its human source"})
    if dropped:
        ledger_path = sb / "concerns" / "JF_concerns.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger["concerns"] = [c for c in (ledger.get("concerns") or [])
                              if c.get("id") not in dropped]
        write_json(ledger_path, ledger)
        _write_seed_coverage(sb, ledger["concerns"])
        fj_path = sb / "guided_review" / "findings.json"
        fj = json.loads(fj_path.read_text(encoding="utf-8"))
        fj["findings"] = [f for f in (fj.get("findings") or [])
                          if f.get("concern") not in dropped]
        write_json(fj_path, fj)
    out = sb / "concern_repair"
    out.mkdir(parents=True, exist_ok=True)
    counts = {"input": len(rows),
              "kept": sum(1 for r in rows
                          if r.get("action") not in ("corrected", "merged", "dropped")),
              "corrected": sum(1 for r in rows if r.get("action") == "corrected"),
              "merged": sum(1 for r in rows if r.get("action") == "merged"),
              "dropped": sum(1 for r in rows if r.get("action") == "dropped"),
              "rejected": sum(1 for r in rows if r.get("verdict") == "rejected")}
    write_json(out / "REPAIR_LEDGER.json",
               {"round": round_no, "rows": rows, "counts": counts,
                "notes": "stub: no repair needed"})
    (out / "REPAIR_LOG.md").write_text("# concern repair (stub)\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "concerns", "run_id": name, "round": round_no,
        "status": "complete", "error": None, "summary": {"rows": len(rows)}})
    return 0


def do_response_audit(sb: Path, name: str, round_no: int) -> int:
    """Stub: confirm every response row."""
    rows = _stub_concern_rows(sb)
    out = sb / "response_audit"
    out.mkdir(parents=True, exist_ok=True)
    audit = {"round": round_no,
             "rows": [{"id": r["id"], "verdict": "confirmed", "defects": [],
                       "reason": "stub: the letter answers the concern truthfully and its "
                                 "changes exist in the final package",
                       "evidence": "stub: re-read the letter block and the package"}
                      for r in rows],
             "coverage": [{"file": f, "examined": 1, "defects": 0,
                           "note": "stub: checked the response deliverable"} for f in
                          ("response/RESPONSE_TO_REVIEWERS.md", "response/response_map.json")
                          if (sb / f).is_file()],
             "notes": "stub: no defects"}
    write_json(out / "RESPONSE_AUDIT.json", audit)
    (out / "RESPONSE_AUDIT.md").write_text("# response audit (stub)\n", encoding="utf-8")
    (out / "coverage.md").write_text("# coverage (stub)\n", encoding="utf-8")
    (out / "UNRESOLVED.md").write_text("none\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "response_audit", "run_id": name, "round": round_no,
        "status": "complete", "error": None,
        "confirmed": len(rows), "defective": 0})
    return 0


def do_response_repair(sb: Path, name: str, round_no: int) -> int:
    """Stub: confirm every response audit row, change nothing."""
    audit_doc = sb / "response_audit" / "RESPONSE_AUDIT.json"
    audit = json.loads(audit_doc.read_text(encoding="utf-8")) if audit_doc.is_file() else {}
    rows = []
    for row in (audit.get("rows") or []):
        rows.append({"id": row.get("id"), "audit_verdict": row.get("verdict"),
                     "verdict": "confirmed", "action": "no-change",
                     "reason": "stub: the audit row reproduces against the letter and package",
                     "evidence": "stub: re-opened the response block and the package"})
    out = sb / "response_repair"
    out.mkdir(parents=True, exist_ok=True)
    counts = {"input": len(rows),
              "kept": sum(1 for r in rows if r.get("action") != "corrected"),
              "corrected": sum(1 for r in rows if r.get("action") == "corrected"),
              "rejected": sum(1 for r in rows if r.get("verdict") == "rejected")}
    write_json(out / "REPAIR_LEDGER.json",
               {"round": round_no, "rows": rows, "counts": counts,
                "residual": ""})
    (out / "REPAIR_LOG.md").write_text("# response repair (stub)\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "response", "run_id": name, "round": round_no,
        "status": "complete", "error": None, "summary": {"rows": len(rows)}})
    return 0


def do_response_draft(sb: Path, name: str, round_no: int) -> int:
    """Stub: the point-by-point response plan written before the revision."""
    rows = _stub_concern_rows(sb)
    out = sb / "response"
    out.mkdir(parents=True, exist_ok=True)
    md = ["# Response to reviewers (stub draft)", ""]
    mapped = []
    for i, row in enumerate(rows, 1):
        cid = str(row.get("id") or f"C{i}")
        md += [f"## {cid}", f"**Comment:** \"{str(row.get('quote') or '')[:120]}\"",
               "**Response:** stub intended answer", "**Planned changes:** none", ""]
        mapped.append({"id": cid, "status": "planned", "response": "stub intended answer",
                       "changes": [], "new_data": []})
    (out / "RESPONSE_TO_REVIEWERS.md").write_text("\n".join(md), encoding="utf-8")
    write_json(out / "response_map.json",
               {"journal_from": "stub-journal", "target_journal": "stub-target",
                "mode": "stub", "rows": mapped})
    write_json(sb / "_pipeline_done.json", {
        "stage": "response_draft", "run_id": name, "round": round_no,
        "status": "complete", "error": None, "summary": {"rows": len(mapped)}})
    return 0


def do_response(sb: Path, name: str, round_no: int) -> int:
    """Stub of the response-to-reviewers letter (modes 2-4)."""
    rows = []
    doc = sb / "concerns" / "JF_concerns.json"
    if doc.is_file():
        rows = (json.loads(doc.read_text(encoding="utf-8")) or {}).get("concerns") or []
    target = sb / "target"
    skip_names = {"changelog.md", "manual_steps.md", "manual_todo.csv",
                  "revision_report.md", "revision_report.json",
                  "diff_ledger.md", "visual_check.md"}
    # The areas a letter must not cite while they are not submitted: the
    # evidence areas (never) and the analysis-code area (unless the root ships
    # it; see postcheck_response's code/ rejection).
    non_submission_dirs = ("raw-data", "raw-data", "human-review-feedback",
                           "llm-review-feedback", "code")
    # ... and the author's own README files are never submitted either.
    readme_name_re = re.compile(r"^readme.*\.(?:md|txt)$", re.I)
    non_manuscript_re = re.compile(
        r"feedback|referee|reviewers?|editors?|editorial|decision"
        r"|response|repl(?:y|ies)|rebuttal|point[-_ ]?by[-_ ]?point", re.I)

    def citable(p: Path) -> bool:
        rel = p.relative_to(target)
        if not p.is_file() or np_aux(p) or p.name.lower() in skip_names:
            return False
        if "work" in rel.parts[:-1]:
            return False
        if any(part in non_submission_dirs for part in rel.parts[:-1]):
            return False
        if readme_name_re.match(p.name):
            return False
        return not non_manuscript_re.search(p.name)

    files = [p.relative_to(target).as_posix() for p in sorted(target.rglob("*"))
             if citable(p)] if target.is_dir() else []
    out = sb / "response"
    out.mkdir(parents=True, exist_ok=True)
    md = ["# Response to reviewers (stub)", ""]
    mapped = []
    for i, row in enumerate(rows, 1):
        cid = str(row.get("id") or f"C{i}")
        md += [f"## {cid}", f"**Comment:** \"{str(row.get('quote') or '')[:120]}\"",
               "**Response:** stub", ""]
        # The response map's `before` span is a real claim: the generic stub has
        # no verified preimage to quote, so it honestly reports a planned change
        # rather than inventing one (F083's gate refuses a fabricated preimage).
        # PAPER_STUB_RESPONSE_ADDRESSED=1 asks for the old addressed-with-change
        # map, for the tests that exercise that path.
        addressed = bool(os.environ.get("PAPER_STUB_RESPONSE_ADDRESSED"))
        changes = []
        if files and addressed:
            # The spans are real claims the postcheck verifies verbatim, so use
            # words the two packages actually carry (never an invented "a -> b").
            _f0 = files[0]
            _text = (target / _f0).read_text(encoding="utf-8", errors="replace")
            _prev = sb / "previous_package" / _f0
            _ptext = (_prev.read_text(encoding="utf-8", errors="replace")
                      if _prev.is_file() else "")
            _words = re.findall(r"[A-Za-z]{3,}", _text)
            _pick = ([w for w in _words if not _ptext or w in _ptext] or _words)
            if len(_pick) >= 2:
                changes = [{"file": _f0, "location": "whole file",
                            "before": _pick[0], "after": _pick[1]}]
            else:
                addressed = False
        mapped.append({"id": cid, "status": "addressed" if addressed else "planned",
                       "response": "stub", "changes": changes, "new_data": []})
    (out / "RESPONSE_TO_REVIEWERS.md").write_text("\n".join(md), encoding="utf-8")
    write_json(out / "response_map.json",
               {"journal_from": "stub-journal", "target_journal": "stub-target",
                "mode": "stub", "rows": mapped})
    write_json(sb / "_pipeline_done.json", {
        "stage": "response", "run_id": name, "round": round_no, "status": "complete",
        "error": None, "summary": {"rows": len(mapped)}})
    return 0


def do_cold_start_review(sb: Path, name: str, round_no: int) -> int:
    """The COLD-START REVIEW stub: a compliant, generic probe deliverable set.

    Reads the format the pipeline's `postcheck_cold_start_review` enforces: a `checked`
    inventory and a findings list (possibly empty). With
    `PAPER_STUB_COLD_START_FINDING` set, one finding X-901 is filed with a real
    verifier -- the stub writes the script and then RUNS it, so the
    orchestrator's own re-run reproduces the declared value -- which exercises
    the merge/disposition/reconciliation chain end to end.
    """
    out = sb / "cold_start_review"
    (out / "scripts").mkdir(parents=True, exist_ok=True)
    doc_count = sum(1 for p in (sb / "base").rglob("*") if p.is_file())
    script = out / "scripts" / "pr001.py"
    script.write_text(
        "from pathlib import Path\n"
        "files = [p for p in Path('base').rglob('*') if p.is_file()]\n"
        "print(len(files))\n",
        encoding="utf-8")
    proc = subprocess.run([sys.executable, str(script)], cwd=str(sb),
                          capture_output=True, text=True, check=False)
    computed = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    assert computed == str(doc_count), (computed, doc_count)
    checked = [{"area": "corpus inventory", "examined": doc_count, "findings": 0},
               {"area": "submission documents", "examined": doc_count, "findings": 0}]
    findings = []
    if os.environ.get("PAPER_STUB_COLD_START_FINDING"):
        checked.append({"area": "stub producer", "examined": 1, "findings": 1})
        findings.append({
            "id": "X-901", "location": "base/manuscript (stub)", "category": 1,
            "check": "stub class", "severity": "Major",
            "evidence": "stub: the corpus inventory contradicts the stub claim",
            "explanation": "stub probe finding for the merge/disposition chain",
            "status": "resolvable",
            "verifier": {"script": "cold_start_review/scripts/pr001.py",
                         "computed": computed,
                         "shows": "the corpus inventory the stub claim was checked against"}})
    write_json(out / "findings_cold_start_review.json", {"checked": checked, "findings": findings})
    (out / "findings_cold_start_review.md").write_text(
        ("| id | severity | explanation |\n|---|---|---|\n"
         + "\n".join(f"| {f['id']} | {f['severity']} | {f['explanation']} |"
                     for f in findings) + "\n") if findings else "(no findings)\n",
        encoding="utf-8")
    (out / "coverage.md").write_text(
        "# Probe coverage (stub)\n\n"
        + "\n".join(f"- {c['area']}: {c['examined']} examined, {c['findings']} finding(s)"
                    for c in checked)
        + "\n- limitations: the stub checks only the corpus inventory\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json",
               {"stage": "cold_start_review", "run_id": name, "round": round_no,
                "status": "complete",
                "findings": len(findings), "verified": len(findings),
                "areas": len(checked)})
    return 0


def do_audit(sb: Path, name: str, round_no: int) -> int:
    """Deterministic auditor: confirm every frozen finding, add nothing.

    The stub mirrors a *conservative* auditor (the one the pipeline always
    accepts): every frozen id is confirmed with a reason, no drop is claimed, so
    the audited list equals the frozen list. The interesting behaviour (drops
    with evidence, promoted `AU-` findings) is exercised by the unit fixtures of
    `test_residual_audit_2026_0921.py`, not by the stub round.
    """
    rev = sb / "guided_review"
    frozen = frozen_finding_rows(rev)
    out = sb / "audit"
    out.mkdir(parents=True, exist_ok=True)
    disps = [{"id": str(f.get("id")), "verdict": "confirm",
              "reason": "stub auditor: the quoted text exists at the stated location",
              "evidence": str(f.get("evidence") or "stub evidence")[:80],
              "severity_after": str(f.get("severity") or "Minor")}
             for f in frozen if f.get("id")]
    write_json(out / "audit.json",
               {"round": round_no, "dispositions": disps, "adds": [],
                "counts": {"confirmed": len(disps), "dropped": 0, "added": 0},
                # The audit contract requires one row per M1-M36/J1-J5 check.
                "coverage": ([{"check": f"M{i}",
                               "disposition": "stub: the sweep was re-derived; clean"}
                              for i in range(1, 37)]
                             + [{"check": f"J{i}",
                                 "disposition": "stub: the pass was re-derived; clean"}
                                for i in range(1, 6)]),
                "notes": "stub auditor: every frozen finding confirmed"})
    (out / "AUDIT.md").write_text(
        "# audit (stub)\n\nEvery frozen finding was confirmed; nothing was dropped.\n",
        encoding="utf-8")
    (out / "DISPOSITION_AUDIT.md").write_text(
        "| rule | row | reviewer's reason | verdict | finding |\n|---|---|---|---|---|\n",
        encoding="utf-8")
    # The discovery round's probe rows are attacked like the reviewer's other
    # dispositions: one row per probe, verdict `stands` in the stub.
    probe_ids = []
    pres = rev / "round2" / "probe_results.md"
    if pres.is_file():
        for line in pres.read_text(encoding="utf-8").splitlines():
            m = re.search(r"\bP2-\d{2,}\b", line)
            if m and m.group(0) not in probe_ids:
                probe_ids.append(m.group(0))
    if probe_ids:
        (out / "PROBE_AUDIT.md").write_text(
            "| probe id | reviewer's disposition | verdict | evidence |\n|---|---|---|---|\n"
            + "".join(f"| {pid} | stub capture | stands | stub: re-checked base/ |\n"
                      for pid in probe_ids),
            encoding="utf-8")
    write_json(sb / "_pipeline_done.json",
               {"stage": "audit", "run_id": name, "round": round_no, "status": "complete",
                "error": None,
                "summary": {"findings_total": len(disps), "confirmed": len(disps),
                            "dropped": 0, "added": 0, "finding_tier_rows_examined": 0,
                            "promoted": 0}})
    return 0


def do_revision(sb: Path, name: str, round_no: int, stage: str) -> int:
    base = sb / ("base" if stage == "revise" else "self")
    out = sb / "revised"
    copy_corpus(base, out, increment_tokens=True,
                extra_line=f"\n<!-- stub edit for {name} -->\n")
    (out / "MANUAL_STEPS.md").write_text(
        "- Verify the accession number [AUTHOR TO COMPLETE: accession number]\n",
        encoding="utf-8")
    (out / "CHANGELOG.md").write_text("# changelog (stub)\n", encoding="utf-8")
    (out / "REVISION_REPORT.md").write_text("# report (stub)\n", encoding="utf-8")
    language_pass_artifact(out, "revised documents")
    # The ledger contract: one row per finding id from the frozen review -- the
    # revise stage consumes guided_review/findings.json AND guided_review/round2/
    # findings_extra.json (the discovery round's X-* ids); the cross stage works
    # from the self/ package, which carries the same ledger back in. A run that
    # lists no row at all cannot prove "no finding was silently dropped".
    changed = [p.relative_to(out).as_posix() for p in sorted(out.rglob("*"))
               if p.is_file() and not np_aux(p)
               and p.name.lower() not in ("changelog.md", "manual_steps.md",
                                          "manual_todo.csv", "revision_report.md",
                                          "revision_report.json", "visual_check.md")
               and "work" not in p.relative_to(out).parts[:-1]]
    rows = []
    for rel in ("guided_review/findings.json", "guided_review/round2/findings_extra.json",
                "revised/revision_report.json"):
        p = sb / rel
        if not p.is_file():
            continue
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found = doc.get("findings") if isinstance(doc, dict) else doc
        for row in (found or []):
            if not isinstance(row, dict):
                continue
            fid = row.get("id")
            if fid and not any(r.get("id") == fid for r in rows):
                rows.append({"id": fid, "verdict": "confirmed", "final_status": "fixed",
                             "rationale": "stub revision applied",
                             "evidence": "chromium-free stub edit marker in the document",
                             "files": changed})
    write_json(out / "revision_report.json",
               rows or [{"id": "F-000", "verdict": "not-found-in-source", "final_status": "discarded",
                         "rationale": "stub: the frozen review listed no finding",
                         "evidence": "stub verified the frozen review findings list is empty"}])
    # The E5 difference-tracking auxiliary, under its current name (the pipeline
    # excludes the whole family from every corpus): this arm's baseline is the
    # round base a1, so the token is a1.
    write_docx(out / "manuscript-p.tracking-a1.docx", "tracked changes auxiliary")
    # visual pass: render the first docx to PDF/PNG when a renderer exists
    vis = out / "VISUAL_CHECK.md"
    docx = sorted(out.glob("*.docx"))
    docx = [d for d in docx if not np_aux(d)] if docx else []
    lines = ["# visual inspection (stub)", ""]
    if docx and shutil.which("pandoc"):
        pdf = docx[0].with_suffix(".pdf")
        r = subprocess.run(["pandoc", str(docx[0]), "-o", str(pdf)], capture_output=True, text=True)
        png = []
        if r.returncode == 0 and pdf.is_file() and shutil.which("pdftoppm"):
            subprocess.run(["pdftoppm", "-r", "60", "-png", "-f", "1", "-l", "1", str(pdf),
                            str(out / "vis")], capture_output=True, text=True)
            png = sorted(out.glob("vis*.png"))
        lines += [f"- renderer: pandoc (content-level; direct Word formatting is dropped)",
                  f"- file: {docx[0].name}; rendered images: {[p.name for p in png]}",
                  "- findings: none (stub)",
                  "- the stub does NOT claim a visual pass: pages NOT visually verified "
                  "(the temporary renders are deleted); the check is handed to the author"]
        if pdf.is_file():
            pdf.unlink()
        for p in png:
            p.unlink()
    else:
        lines += ["- no renderer available in this stub run; pages NOT visually verified (stub)"]
    vis.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if stage == "cross":
        (out / "DIFF_LEDGER.md").write_text("# ledger (stub)\n", encoding="utf-8")
    summary = ({"findings_total": 1, "fixed": 1, "critical_remaining": 0,
                "writing_remaining": 0, "manual_items": 1}
               if stage == "revise" else
               {"ported": 1, "kept_base": 0, "ignored_cosmetic": 0, "shared_defects_left": 0,
                "critical_remaining": 0, "writing_remaining": 0, "manual_items": 1})
    write_json(sb / "_pipeline_done.json", {"stage": stage, "run_id": name,
                                            "round": round_no, "status": "complete",
                                            "error": None, "summary": summary})
    return 0


def language_pass_artifact(out: Path, label: str) -> None:
    """The L1-L11 language-pass artifact every package-producing stage owes.

    One change row plus one COVERAGE row per step (a step that changed nothing
    still gets a row), which is what the postcheck parses.
    """
    work = out / "work"
    work.mkdir(parents=True, exist_ok=True)
    lines = ["# language pass (stub) — L1-L11", "",
             "| step | location | before | after | reason |",
             "|---|---|---|---|---|",
             f"| L9 | {label} | stub: stiff phrasing | stub: smoother phrasing | stub row |",
             "", "## coverage", "",
             "| step | rows changed | note |", "|---|---|---|"]
    for i in range(1, 12):
        lines.append(f"| L{i} | {'1' if i == 9 else '0'} | stub: no further change needed |")
    (work / "R6_language.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def do_rewrite(sb: Path, name: str, round_no: int, prompt: str = "") -> int:
    """The rewrite arm: a full candidate in rewritten/ from the round's base."""
    out = sb / "rewritten"
    copy_corpus(sb / "base", out, increment_tokens=True,
                extra_line=f"\n<!-- stub rewrite for {name} -->\n")
    m = re.search(r"THIS ARM'S LEVEL:\s*(STRUCTURAL|SENTENCE)", prompt or "", re.I)
    level = (m.group(1).lower() if m else "structural")
    other = "sentence" if level == "structural" else "structural"
    (out / "REWRITE_REPORT.md").write_text(
        "# rewrite report (stub)\n\n"
        f"Level: {level}\n\n"
        "## ORGANIZATION MAP\n- stub: one move, for testing\n"
        f"## DELIBERATELY UNCHANGED\n- stub: the science\n"
        f"- stub: the {other}-level work belongs to the other candidate of this round\n"
        "## PROBLEMS SURFACED\n- stub: none\n"
        "## WHAT THE REWRITE INTENTIONALLY LEFT BROKEN\n- stub: none\n",
        encoding="utf-8")
    language_pass_artifact(out, "rewritten documents")
    (out / "MANUAL_STEPS.md").write_text("- (stub) none\n", encoding="utf-8")
    (out / "CHANGELOG.md").write_text("# changelog (stub rewrite)\n", encoding="utf-8")
    (out / "VISUAL_CHECK.md").write_text(
        "# visual inspection (stub rewrite)\n\n"
        "- no renderer used by this stub; pages NOT visually verified (stub)\n",
        encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "rewrite", "run_id": name, "round": round_no, "status": "complete",
        "error": None,
        "summary": {"reorganized_sections": 1, "problems_surfaced": 0,
                    "critical_remaining": 0, "writing_remaining": 0, "manual_items": 0}})
    return 0


def do_integration(sb: Path, name: str, round_no: int) -> int:
    """The integration arm: self/ reworked with the WHOLE pool as donors."""
    out = sb / "integrated"
    copy_corpus(sb / "self", out, increment_tokens=True,
                extra_line=f"\n<!-- stub edit for {name} -->\n")
    donor_ids = sorted(p.name for p in (sb / "others").iterdir() if p.is_dir()) \
        if (sb / "others").is_dir() else []
    # The ledger contract: one row per difference with its own artifact, its
    # size class (both classes, because the pool carries both rewrite levels)
    # and its effect on the frozen findings.
    diffs = out / "work" / "diffs"
    diffs.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, d in enumerate(donor_ids, 1):
        size = "large" if i % 2 == 1 else "small"
        art = f"integrated/work/diffs/D-{i:03d}.md"
        (diffs / f"D-{i:03d}.md").write_text(
            f"# D-{i:03d} ({size}, donor {d})\n\n"
            + ("## outline diff\n- self: (stub outline)\n- donor: (stub outline)\n"
               "- merged: (stub outline)\n" if size == "large"
               else "## before/after\n- self: (stub sentence)\n- donor: (stub sentence)\n"
                    "- shipped: (stub sentence)\n"),
            encoding="utf-8")
        rows.append(f"| D-{i:03d} | {d} | (e) | {size} | stub: donor wording | "
                    f"stub: self wording | keep-self | rejected | "
                    f"stub: no ported difference | none | {art} | none |")
    # Contract v5: the round's frozen discovery list is reconciled BY ID (the
    # revise arm resolved it; the integrated package must not lose a fix). One
    # row per X id, with its `finding effect`.
    for cid in discovery_ids(sb):
        rows.append(f"| {cid} | (discovery) | frozen_discovery/findings_extra.json | small | "
                    f"— | — | keep-self | rejected | stub: discovery reconciliation (no donor "
                    f"carries a differing fix) | none | integrated/work/diffs/D-000.md | "
                    f"NO-DONOR-FIX: preserves {cid} |")
    (out / "DIFF_LEDGER.md").write_text(
        "# diff ledger (stub integration)\n\n"
        "| id | donor | location | size | donor says | self says | verdict | "
        "revalidated | why | effect | artifact | finding effect |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        + "\n".join(rows) + "\n", encoding="utf-8")
    language_pass_artifact(out, "integrated documents")
    (out / "MANUAL_STEPS.md").write_text(
        "- (stub) none\n", encoding="utf-8")
    (out / "CHANGELOG.md").write_text("# changelog (stub integration)\n", encoding="utf-8")
    (out / "VISUAL_CHECK.md").write_text(
        "# visual inspection (stub integration)\n\n"
        "- no renderer used by this stub; pages NOT visually verified (stub)\n",
        encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {
        "stage": "integrate", "run_id": name, "round": round_no, "status": "complete",
        "error": None,
        "summary": {"ported": 0, "kept_base": 0, "ignored_cosmetic": 0,
                    "shared_defects_left": len(donor_ids), "donors_read": len(donor_ids),
                    "critical_remaining": 0, "writing_remaining": 0, "manual_items": 0}})
    return 0


def stub_basis(score: int) -> dict:
    """The graded basis (judge contract v2) for a deterministic stub score.

    The stub judges a whole-tree digest, so the ledger can only cite the
    digest ordering; the tier/severity below is what the score allows (a
    |score| <= 2 never needs a MAJOR/CRITICAL item outside formatting, but a
    non-zero score always needs an item on its own side).
    """
    if score > 0:
        return {"basis": "consistency",
                "resolved": [{"check": "M1", "tier": "consistency", "severity": "minor",
                              "evidence": "stub: target digest sorts ahead of the opponent"}],
                "introduced": []}
    if score < 0:
        return {"basis": "consistency", "resolved": [],
                "introduced": [{"check": "M1", "tier": "consistency", "severity": "minor",
                                "evidence": "stub: opponent digest sorts ahead of the target"}]}
    return {"basis": "none", "resolved": [], "introduced": []}


JUDGE_CHECK_IDS = ([f"M{i}" for i in range(1, 18)]
                   + ["M18", "M19", "M20", "M21", "M22", "M23", "M24"]
                   + [f"J{i}" for i in range(1, 5)])


def stub_checks(score: int) -> dict:
    """Per-opponent coverage map (every frozen check id disposed)."""
    out = {c: "clean -- stub: deterministic digest comparison" for c in JUDGE_CHECK_IDS}
    if score:
        out["M1"] = "findings -- stub: digest ordering (see resolved/introduced)"
    return out


def write_judge_discovery(sb: Path, labels) -> None:
    """The judge's OWN discovery pass (contract v5): one disposed file per side.

    The stub disposes the shared seed candidates `clean` for the target and
    every opponent label, so the sandbox mirrors a session that ran the pass
    with equal scrutiny on every side (the determinism of the stub leaves no
    discovery finding to score).
    """
    dd = sb / "judge_review" / "discovery"
    dd.mkdir(parents=True, exist_ok=True)
    classes = [
        ("value consistency", "compare every reported value with the shipped data"),
        ("convention drift", "check spelling/hyphenation/term families across documents"),
        ("expected-but-absent", "check tests, n, error-bar definitions and scales"),
        ("leftover tokens", "check for meta-commentary and disagreeing duplicates"),
        ("sibling symmetry", "compare panels, labels and sections of one family"),
    ]
    header = ("| class | probe | checked | disposition |\n|---|---|---|---|\n")
    for side in ["target", *labels]:
        rows = "\n".join(f"| {c} | {p} | {side}/ (stub) | "
                         f"clean - checked: {side}/ (stub) |" for c, p in classes)
        (dd / f"{side}.md").write_text(
            f"# discovery pass (stub) - {side}\n\n{header}{rows}\n", encoding="utf-8")


def do_judge(sb: Path, name: str, round_no: int, prompt: str) -> int:
    token = re.search(r'"target_id":\s*"([^"]+)"', prompt).group(1)
    jidx = int(re.search(r'"judge_index":\s*(\d+)', prompt).group(1))
    labels = re.findall(r"no more, no fewer:\s*(.+)", prompt)[0].strip()
    labels = [x.strip() for x in labels.split(",")]
    tdig = digest_tree(sb / "target")
    comps = []
    for lab in labels:
        odig = digest_tree(sb / "field" / lab)
        score = 0 if tdig == odig else (1 if tdig > odig else -1)
        comps.append({"opponent_label": lab, "score": score,
                      "reason": "stub deterministic comparison",
                      "checks": stub_checks(score), **stub_basis(score)})
    # No "round": a judge session is never told which round it belongs to (the
    # run id is an opaque token), so the sheet cannot carry one.
    write_json(sb / "scores.json", {"run_id": name, "target_id": token,
                                    "judge_index": jidx, "comparisons": comps,
                                    "notes": "stub"})
    jr = sb / "judge_review"
    (jr / "artifacts").mkdir(parents=True, exist_ok=True)
    write_judge_discovery(sb, labels)
    (jr / "inventory.md").write_text("# inventory (stub)\n", encoding="utf-8")
    (jr / "artifacts" / "M1_acronyms.md").write_text("| row |\n|---|\n", encoding="utf-8")
    (jr / "artifacts" / "VIS_visual.md").write_text(
        "# visual inspection (stub)\n\nstub: pages NOT visually verified (no renderer); "
        "handed to the author\n", encoding="utf-8")
    write_json(sb / "_pipeline_done.json", {"stage": "judge", "run_id": name,
                                            "status": "complete", "error": None})
    return 0



def _revision_audit_stub(sb: Path) -> int:
    """Write the audit's repair plan: empty by default, one stub row on request.

    The pipeline seeds revision_audit/DELETED_PARAGRAPHS.md with one EMPTY
    disposition cell per base paragraph the revision removed. The stub must
    dispose those rows like a real auditor (the deletion audit is a gate), or a
    revision with a normal edited paragraph fails every time on the empty cell --
    which is exactly how the PKG-2 end-to-end fixture broke.
    """
    out = sb / "revision_audit"
    out.mkdir(parents=True, exist_ok=True)
    fill_seeded_tables(out)
    rows = []
    if os.environ.get("PAPER_STUB_REVISION_AUDIT_ROWS"):
        targets = [p for p in sorted((sb / "revised").rglob("*.md"))
                   if p.name.lower() not in ("changelog.md", "manual_steps.md",
                                             "manual_todo.csv", "readme-author-to-complete.md",
                                             "revision_report.md", "visual_check.md")
]
        if targets:
            rel = targets[0].relative_to(sb / "revised").as_posix()
            rows = [{"id": "RP-001", "finding": "none", "file": rel,
                     "location": "stub", "wrong": "", "correct": "stub-correct",
                     "basis": "stub", "edit": "append the stub repair marker",
                     "evidence": "stub"}]
    write_json(out / "REPAIR_PLAN.json", {"rows": rows})
    (out / "REPAIR_PLAN.md").write_text(
        "# repair plan (stub)\n\n" + ("1 row\n" if rows else "No rows.\n"),
        encoding="utf-8")
    return 0


def _revision_repair_stub(sb: Path) -> int:
    """Apply the stub plan: append a marker and record the re-validation ledger."""
    audit_dir = sb / "revision_audit"
    plan = json.loads((audit_dir / "REPAIR_PLAN.json").read_text(encoding="utf-8"))
    ledger = []
    for row in plan.get("rows") or []:
        target = sb / "revised" / str(row.get("file") or "")
        if not target.is_file():
            ledger.append({"id": row.get("id"), "verdict": "rejected",
                           "reason": "file not found", "files": []})
            continue
        old_text = target.read_text(encoding="utf-8")
        marker = str(row.get("correct") or "<!-- stub bounded repair -->")
        new_text = old_text.rstrip("\n") + "\n" + marker + "\n"
        target.write_text(new_text, encoding="utf-8")
        ledger.append({"id": row.get("id"), "verdict": "confirmed", "reason": "stub",
                       "before": old_text, "after": new_text,
                       "files": [str(row.get("file"))],
                       "basis": "stub"})
    write_json(sb / "revised" / "REPAIR_LEDGER.json", {"rows": ledger})
    # The bounded-repair prompt requires the repair run's own completion marker;
    # F29 removed the postcheck's fabricated fallback, so a stub repair that
    # writes only the ledger now (correctly) fails as an unfinished attempt.
    name = sb.name
    m = re.search(r"r(\d+)_", name)
    round_no = int(m.group(1)) if m else 1
    write_json(sb / "_pipeline_done.json", {
        "stage": "revision_repair", "run_id": name, "round": round_no,
        "status": "complete", "summary": {}})
    return 0


def revision_aux_session(prompt_text: str) -> str:
    """Which post-revise auxiliary session a prompt asks for ('' = a stage).

    The REVISION AUDIT and the BOUNDED REPAIR run as extra sessions inside the
    revise run's sandbox, with their own prompt on stdin (see
    `run_revision_chain`). Wrappers that read the prompt themselves (the timed,
    stray-signal and artifact-repair stubs) use this to delegate the auxiliary
    prompt UNCHANGED and skip the stage-level side effects their environment
    variables otherwise trigger for the same run id -- otherwise the audit
    session would re-run the revise stage or move the stage's marker again.
    """
    if "REVISION AUDITOR" in (prompt_text or ""):
        return "revision_audit"
    if "BOUNDED REPAIR" in (prompt_text or ""):
        return "revision_repair"
    return ""


def main(prompt_text: str = None) -> int:
    sb = Path.cwd()
    if prompt_text is None:
        try:
            prompt_text = sys.stdin.read()
        except Exception:  # noqa: BLE001
            prompt_text = ""
    # Mandatory post-write sessions use their own sandbox and protocol.
    # Keep them distinct from the original author and revision-audit stubs.
    if (prompt_text or "").startswith("INDEPENDENT WRITE AUDITOR"):
        write_json(sb / "AUDIT.json", {"rows": [], "blocked": []})
        return 0
    if "INDEPENDENT REPAIR VERIFIER" in (prompt_text or ""):
        rows = json.loads(os.environ.get("PAPER_STUB_VERIFY_ROWS") or "[]")
        write_json(sb / "AUDIT.json", {"rows": rows, "blocked": []})
        return 0
    if (prompt_text or "").startswith("BOUNDED WRITE REPAIR"):
        raise RuntimeError("the default stub writes an empty write-audit plan")
    aux = revision_aux_session(prompt_text)
    if aux == "revision_audit":
        return _revision_audit_stub(sb)
    if aux == "revision_repair":
        return _revision_repair_stub(sb)
    prompt = prompt_text or (sb / "PROMPT.md").read_text(encoding="utf-8")
    name = sb.name
    m = re.search(r"r(\d+)_", name)
    round_no = int(m.group(1)) if m else 1
    if name.endswith("_concern_audit"):
        return do_concern_audit(sb, name, round_no)
    if name.endswith("_concern_repair"):
        return do_concern_repair(sb, name, round_no)
    if name.endswith("_response_draft"):
        return do_response_draft(sb, name, round_no)
    if name.endswith("_response_audit"):
        return do_response_audit(sb, name, round_no)
    if name.endswith("_response_repair"):
        return do_response_repair(sb, name, round_no)
    if name == "template_rewrite":
        out = sb / "out"
        out.mkdir(exist_ok=True)
        for source in sorted((sb / "source").rglob("*")):
            if source.is_file():
                target = out / source.relative_to(sb / "source")
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
        (out / "REPLACEMENT_LEDGER.md").write_text(
            '# Conformance ledger\n\n```json\n{"exceptions": []}\n```\n', encoding="utf-8")
        write_json(sb / "_pipeline_done.json", {"stage": "template-rewrite", "status": "complete"})
        return 0
    if name.endswith("_feedback"):
        return do_feedback(sb, name, round_no)
    if name.endswith("_concerns"):
        return do_concerns(sb, name, round_no)
    if name.endswith("_response"):
        return do_response(sb, name, round_no)
    if name.endswith("_cold_start_review") or name.endswith("_cold_start_review"):
        return do_cold_start_review(sb, name, round_no)
    if name.endswith("_review") or name.endswith("_guided_review"):
        return do_review(sb, name, round_no)
    if name.endswith("_audit") or name.endswith("_review_finding_filtering"):
        return do_audit(sb, name, round_no)
    if re.search(r"_(?:wstruct|wsent)\d+$", name):
        return do_rewrite(sb, name, round_no, prompt)
    if re.search(r"_a\d+_revise$", name):
        return do_revision(sb, name, round_no, "revise")
    if re.search(r"_i\d+$", name):
        return do_integration(sb, name, round_no)
    # A judge run id is an OPAQUE token ("judge_<token>_j<k>"): it carries no
    # round or arm, so match on its own prefix.
    if "_judge_" in name or name.startswith("judge_"):
        return do_judge(sb, name, round_no, prompt)
    print(f"stub: unknown sandbox {sb}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
