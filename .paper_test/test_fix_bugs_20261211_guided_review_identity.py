#!/usr/bin/env python3
"""Regressions for the seeded-table identity gate and its pre-flight (2026-12-11).

Run:  python3 .paper_test/test_fix_bugs_20261211_guided_review_identity.py

Two completed guided-review attempts were failed with "the seeded rows were
DELETED or REPLACED" while every row was present:

  * attempt 1 ANNOTATED a seeded identity cell (`p4` -> `<doc> p4`,
    `caption 1` -> `caption 1 (S1-S22 template)`);
  * attempt 2 separated the rows with BLANK LINES, and a strict "a blank line
    ends the table" parse turned rows 2..N into one-row tables whose data row
    became the header (12 of 13 M18 rows).

The pre-flight could not see either: the identity gate needs pins derived from
`base/` with the root's config, so `sandbox_selfcheck` skipped it and reported
"[ok] the paperwork checks passed" on the very sandbox the postcheck failed.

This suite pins the fixes:

  * `parse_markdown_blocks` tolerates a blank line INSIDE a table (and records
    it) while a genuinely new table (header + separator) still splits;
  * `seeded_identity_problems` is ONE implementation shared by the postcheck and
    the pre-flight, and its message names the failing cell and the mechanism
    (annotation, split table, duplicate identity, moved row);
  * `_ev_seeded_pins` builds the pins the materializer captures beside the seed
    (`work/SEED_PINS.json`), which the cache carries;
  * `artifact_quality_report(seeded_row_pins=...)` -- the pre-flight's call --
    reproduces the postcheck's verdict.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("fix_20261211_identity",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)

FAILS: list[str] = []


def check(name: str, cond, detail="") -> None:
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


HEAD = "| rule | location | evidence | disposition |"
SEP = "|---|---|---|---|"


def blocks(text: str):
    return pp._markdown_blocks_from_text(text)


def identity_problems(text: str, pins: list) -> list:
    return pp.seeded_identity_problems(blocks(text), pins)


def pin(rows, columns=("rule", "location", "evidence"), label="M20"):
    return {"columns": list(columns), "count": len(rows), "label": label,
            "rows": [[pp._seed_cell(c) for c in row] for row in rows]}


def main() -> int:
    print()
    print("== A. a blank line between table rows does not end the table ==")
    split = (HEAD + "\n" + SEP + "\n"
             "| fmt-a | p4 | e1 | OK |\n\n"
             "| fmt-b | p9 | e2 | OK |\n\n"
             "| fmt-c | p12 | e3 | OK |\n")
    b = blocks(split)
    check("blank-separated rows parse as ONE table", len(b) == 1 and len(b[0]["rows"]) == 3,
          [(len(x["rows"]), x.get("blank_splits")) for x in b])
    check("the tolerated splits are counted", b and b[0].get("blank_splits") == 2,
          b[0].get("blank_splits") if b else None)

    two = (HEAD + "\n" + SEP + "\n| 1 | d | p4 | OK |\n\n"
           + HEAD + "\n" + SEP + "\n| 1 | e | p1 | OK |\n")
    b2 = blocks(two)
    check("a REAL second table (header + separator) still splits",
          len(b2) == 2 and [len(x["rows"]) for x in b2] == [1, 1],
          [len(x["rows"]) for x in b2])

    wrapped = HEAD + "\n" + SEP + "\n| 1 | d | p4 | OK |\ncontinuation | more |\n"
    b3 = blocks(wrapped)
    check("a wrapped (non-row) line still ends the table", len(b3) == 1
          and len(b3[0]["rows"]) == 1, [len(x["rows"]) for x in b3])

    print()
    print("== B. the gate's message names the failing cell, not just 'deleted' ==")
    good = ["fmt-im4", "p169", "image image4.png"]
    annotated = (HEAD + "\n" + SEP + "\n"
                 "| fmt-im4 | submit-cnb-37-2-mainText.docx p169 | image image4.png | OK |\n")
    problems = identity_problems(annotated, [pin([good])])
    text = " ".join(problems)
    check("an annotated identity cell is reported", len(problems) == 1, problems)
    check("... naming the delivered cell and the seed cell",
          "submit-cnb-37-2-maintext.docx p169" in text and "`p169`" in text, text[:300])
    check("... and the mechanism (the seed cell is reproduced as given)",
          "reproduced as given" in text)

    merged = (HEAD + "\n" + SEP + "\n| fmt-a | p1 | x | OK |\n")
    problems = identity_problems(merged, [pin([["fmt-a", "p1", "x"], ["fmt-a", "p9", "x"]])])
    check("a delivered table that dropped one of two seeded rows is reported",
          len(problems) == 1 and "p9" in problems[0], problems)

    absent = (HEAD + "\n" + SEP + "\n| 1 | d | p1 | OK |\n")
    problems = identity_problems(absent, [pin([["other-rule", "p7", "z"]])])
    check("an absent/moved row says so instead of guessing a near miss",
          len(problems) == 1 and "ABSENT or was MOVED" in problems[0], problems)

    dup = (HEAD + "\n" + SEP + "\n| 1 | d | p4 | OK |\n")
    problems = identity_problems(dup, [pin([["fmt-x", "p4", "e"], ["fmt-x", "p4", "e"]])])
    text = " ".join(problems)
    check("a seeded identity that appears twice is called out",
          "is seeded 2 time(s)" in text and "carries 0" in text, text[:400])

    print()
    print("== C. the pre-flight runs the postcheck's own verdict ==")
    tmp = Path(tempfile.mkdtemp(prefix="mag_identity_"))
    art = tmp / "artifacts"
    art.mkdir(parents=True)
    (art / "M20_formatting.md").write_text(annotated, encoding="utf-8")
    plain = pp.artifact_quality_report(tmp, require_files=True)
    check("without pins the preview cannot see the identity mismatch (the old behaviour)",
          not any("code-seeded" in p for ps in plain.values() for p in ps), plain)
    with_pins = pp.artifact_quality_report(
        tmp, require_files=True,
        seeded_row_counts={"artifacts/M20_formatting.md": 1},
        seeded_row_pins={"artifacts/M20_formatting.md": [pin([good])]})
    check("with the captured pins the preview reports it",
          any("code-seeded" in p for p in with_pins.get("artifacts/M20_formatting.md", [])),
          with_pins)

    print()
    print("== D. the pins are captured beside the seed and cached ==")
    ev = {"captions": {"captions": [{"document": "d.docx", "caption": "Figure 1",
                                     "words": 159, "over_limit": False, "excerpt": "x"}]},
          "numbers": {"rows": [{"document": "d.docx", "document_paragraph": 2,
                                "number": "5", "unit": ""}]}}
    pins = pp._ev_seeded_pins(ev)
    check("the evidence pack alone yields the M18 pin",
          pins["artifacts/M18_caption_words.md"][0]["columns"]
          == ["document", "caption", "words"]
          and pins["artifacts/M18_caption_words.md"][0]["count"] == 1, pins.keys())
    check("... and the M4 pin (the table whose rows the gate also pins)",
          pins["artifacts/M4_numbers.md"][0]["columns"]
          == ["document", "paragraph", "number", "unit"]
          and pins["artifacts/M4_numbers.md"][0]["rows"] == [["d.docx", "2", "5", ""]],
          pins.get("artifacts/M4_numbers.md"))
    check("the materializer writes the pins beside the seed",
          "SEED_PINS_FILE" in (WS / "paper_pipeline_parts/p04_utils.py").read_text(
              encoding="utf-8")
          and "_ev_seeded_pins(ev)" in (WS / "paper_pipeline_parts/p04_utils.py").read_text(
              encoding="utf-8"))
    cache_files = getattr(pp, "EVIDENCE_CACHE_ORCHESTRATOR_FILES", None)
    if cache_files is None:
        # A tree without the evidence cache (introduced later than its pins) has
        # nothing to whitelist; the preview still reads the captured file.
        print("[ok ] no evidence cache in this tree: nothing to whitelist")
    else:
        check("the evidence cache carries the pins (a cache hit keeps the preview usable)",
              pp.SEED_PINS_FILE in cache_files, pp.SEED_PINS_FILE)
    check("the review prompt states the identity rule",
          "THE SEEDED CELLS ARE INPUTS" in pp.evidence_pack_block("review"))
    # The pins file is SANDBOX-writable: a corrupt copy must degrade the preview,
    # never crash the pre-flight the session is told to trust.
    bad = tmp / "guided_review" / "work"
    bad.mkdir(parents=True, exist_ok=True)
    (bad / pp.SEED_PINS_FILE).write_text(
        json.dumps({"artifacts/M20_formatting.md": [{"count": "not-a-number"},
                                                    "junk"],
                    "artifacts/M19_length.md": {"count": 3}}), encoding="utf-8")
    pins_bad, counts_bad = pp._sandbox_seed_pins(tmp)
    check("a corrupt pins file degrades to the tables that parse",
          pins_bad is not None and list(pins_bad) == ["artifacts/M20_formatting.md"]
          and counts_bad == {"artifacts/M20_formatting.md": 0}, (pins_bad, counts_bad))
    (bad / pp.SEED_PINS_FILE).write_text("{not json", encoding="utf-8")
    check("an unparseable pins file disables only the preview",
          pp._sandbox_seed_pins(tmp) == (None, None))
    # The file is an INPUT, not agent work: otherwise a freshly materialized
    # sandbox reads as "already contains work" and the run PAUSES without ever
    # launching the agent (the whole e2e round failed this way).
    seeded = pp.seeded_evidence_paths(tmp)
    want = tmp / pp.GUIDED_REVIEW_DIR / "work" / pp.SEED_PINS_FILE
    check("the pins file is a seeded input, not agent work", want in seeded,
          sorted(str(x) for x in seeded if "SEED" in str(x)))

    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} check(s): {', '.join(FAILS)}")
        return 1
    print("ALL fix_bugs_20261211_guided_review_identity CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
