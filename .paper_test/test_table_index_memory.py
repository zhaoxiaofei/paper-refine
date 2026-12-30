#!/usr/bin/env python3
"""The provenance index must be LINEAR in table size (2026-11-28 OOM).

Run:  python3 .paper_test/test_table_index_memory.py

A deposited grid (`raw-data/source_data/Fig2_scWGS_caller_grid.tsv`, 268,516
lines x 11 columns) made `run-decide` grow to 112 GB anon-rss and be killed by
the OOM killer 47 minutes into the round, before its first session launched:

  * `_table_value_index(..., rich=True)` wrote `list(rows or ())` into EVERY
    cell hit, and `rows` was the column's full row-label list -- so a table with
    R rows cost O(R) places per hit and O(R^2 * candidates) in total. At 268k
    rows that is terabytes of list objects for one file.

  * `_number_proof_context_ok` re-tokenized every row label for every candidate
    proof (`scored = [...]` over R rows per call), which is O(R) CPU per check
    on the same grid even after the copy is gone.

The fix shares ONE immutable label tuple per table and memoizes the row-label
tokens. This suite pins the three properties that regression would break:

  1. every hit of a table shares ONE `rows` object, holding every data row;
  2. the index is linear in cells x candidates (no per-hit copy of the labels);
  3. the row-identity verdict is UNCHANGED (the sharing may not alter a proof);
  4. a 10k-row table indexes inside a bounded address space (the pre-fix code
     needed ~29 GB for this shape and would fail here instead of OOM-killing
     the machine).
"""
from __future__ import annotations

import importlib.util
import os
import resource
import sys
import time
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)

FAILS = []


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


fmt = _load("paper_tbl_mem_fmt", WS / "paper_docx_format.py")


def check(name, cond, detail=""):
    print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def grid(rows: int, cols: int = 3) -> str:
    """A tabular text file with `rows` data rows and `cols` numeric columns."""
    names = [f"m{i}" for i in range(cols)]
    out = [",".join(["row"] + names)]
    for r in range(rows):
        out.append(f"r{r}," + ",".join(f"{r + c + 1}" for c in range(cols)))
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# 1. one shared label tuple per table
# ---------------------------------------------------------------------------
def test_shared_rows():
    print()
    print("== every hit of a table shares ONE row-label tuple ==")
    tables = [("grid.csv", grid(400, 3))]
    index = fmt._table_value_index(tables, True)
    hits = [h for v in index.values() for h in v]
    cells = [h for h in hits if h["kind"] == "cell"]
    check("the index is not empty", bool(cells), f"{len(cells)} cell hit(s)")
    if not cells:
        return
    first = cells[0]["rows"]
    check("`rows` is one shared object across every cell hit",
          len({id(h["rows"]) for h in cells}) == 1,
          f"{len({id(h['rows']) for h in cells})} distinct object(s)")
    check("the shared tuple carries every data row, in order",
          tuple(first) == tuple(f"r{r}" for r in range(400)),
          f"{len(first)} label(s)")
    # The row identity must still be the row the value came from.
    hit = next(h for h in cells if h["row"] == "r7")
    check("a cell hit still names its own row", hit["row"] in first, hit["row"])
    check("an aggregate hit carries no row list",
          all(h["rows"] == () for h in hits if h["kind"] != "cell"))
    # The token index is one shared object per table, and a table whose labels
    # carry no token gets an EMPTY index (the hot path then costs nothing).
    check("every cell hit shares ONE row-token index",
          len({id(h["row_index"]) for h in cells}) == 1,
          f"{len({id(h['row_index']) for h in cells})} distinct object(s)")
    empty = fmt._table_value_index([("ids.csv", "id,age\nx1,4\nx2,5\nx3,6\n")], True)
    empty_hit = next(h for v in empty.values() for h in v if h["kind"] == "cell")
    check("a token-less label set yields an empty index",
          empty_hit["row_index"] == {}, str(empty_hit["row_index"])[:60])


# ---------------------------------------------------------------------------
# 2. linear in cells x candidates
# ---------------------------------------------------------------------------
def test_linear_size():
    print()
    print("== the index is linear in cells x candidates ==")
    rows = 300
    index = fmt._table_value_index([("grid.csv", grid(rows, 3))], True)
    hits = sum(len(v) for v in index.values())
    # 3 numeric columns x `rows` cells x the candidate spellings of each value.
    per_cell = hits / (3 * rows)
    check("hits = cells x candidates, not cells x rows", 1.0 < per_cell < 40.0,
          f"{hits} hits for {3 * rows} cells = {per_cell:.1f} per cell")
    small = fmt._table_value_index([("grid.csv", grid(rows // 2, 3))], True)
    hits_small = sum(len(v) for v in small.values())
    check("halving the rows halves the index (no quadratic term)",
          0.4 < hits_small / (hits or 1) < 0.6, f"{hits_small} vs {hits}")


# ---------------------------------------------------------------------------
# 3. the proof verdict is unchanged
# ---------------------------------------------------------------------------
def _row_identity_ok(hit, written, fallback):
    """The pre-fix cell branch, kept here as the reference (a FULL label scan).

    Mirrors the function exactly: a sentence that names a row must name THE hit
    row, and the column/file context must still overlap the sentence.
    """
    hit_row = str(hit.get("row") or "").strip()
    known = [str(x).strip() for x in hit.get("rows") or () if str(x).strip()]
    scored = [(len(fmt._context_tokens(x) & written), x) for x in known]
    best = max((s for s, _x in scored), default=0)
    if best and hit_row not in {x for s, x in scored if s == best}:
        return False
    return fallback


def test_verdict_unchanged():
    print()
    print("== the row-identity verdict is unchanged ==")
    tables = [("cohort.csv",
               "sample,age,cells\n"
               "control,42,10\n"
               "treated,42,20\n"
               "treated child,7,3\n"
               "treated adult,9,4\n")]
    index = fmt._table_value_index(tables, True)
    hits = [h for v in index.values() for h in v if h["kind"] == "cell"]
    check("cell hits were produced", bool(hits), f"{len(hits)} hit(s)")
    sentences = [
        "The control cohort age was 42.",
        "The treated adult cohort age was 42.",
        "The treated adult cohort age was 9.",
        "We processed 20 cells in the treated arm.",
        "The treated child held 3 cells.",
        "Nothing in this sentence names a table row at all.",
    ]
    mismatches, compared = [], 0
    for text in sentences:
        written = fmt._context_tokens(text)
        row = {"number": "42", "kind": "main", "document": "m", "sentence": text}
        for hit in hits:
            fallback = bool(written & (fmt._context_tokens(hit["column"])
                                       | fmt._context_tokens(hit["file"])))
            want = _row_identity_ok(hit, written, fallback)
            got = fmt._number_proof_context_ok(row, hit)
            compared += 1
            if got != want:
                mismatches.append((text, hit["row"], want, got))
    check("the indexed lookup agrees with a FULL label scan on every case",
          compared > 20 and not mismatches,
          f"{compared} case(s), {len(mismatches)} mismatch(es): {mismatches[:3]}")

    # The documented defect the rule exists for (F-003/F01): a sentence naming
    # the CONTROL row must not be proved by the TREATED row's 42.
    ctl = next(h for h in hits if h["row"] == "control" and h["column"] == "age")
    trt = next(h for h in hits if h["row"] == "treated" and h["column"] == "age")
    check("the control sentence is proved by the control row",
          fmt._number_proof_context_ok(
              {"number": "42", "kind": "main", "sentence": "The control cohort age was 42."},
              ctl))
    check("...and NOT by the treated row's identical 42",
          not fmt._number_proof_context_ok(
              {"number": "42", "kind": "main", "sentence": "The control cohort age was 42."},
              trt))

    # The memoized tokenizer must be transparent.
    labels = ["treated adult", "r0", "srr12345", "", "values of the table"]
    check("the memoized tokens equal the un-memoized ones",
          all(fmt._context_tokens_frozen(x) == fmt._context_tokens(x) for x in labels))


# ---------------------------------------------------------------------------
# 4. bounded address space on a realistic shape
# ---------------------------------------------------------------------------
def test_bounded_memory():
    print()
    print("== a 10k-row table indexes inside a bounded address space ==")
    # The pre-fix shape needs ~29 GB for this table. A platform without
    # RLIMIT_AS (or with a hard limit below the cap) skips the cap rather than
    # erroring out: the structural checks above still pin the sharing.
    if not hasattr(resource, "RLIMIT_AS"):
        print("[skip] RLIMIT_AS is not available on this platform")
        return
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    cap = 4 * 1024 ** 3
    if hard != resource.RLIM_INFINITY:
        cap = min(cap, hard)
    if cap < 512 * 1024 ** 2:
        print(f"[skip] RLIMIT_AS hard limit is only {cap // 2**20} MB")
        return
    try:
        resource.setrlimit(resource.RLIMIT_AS, (cap, hard))
    except (ValueError, OSError) as e:
        print(f"[skip] cannot lower RLIMIT_AS ({e})")
        return
    try:
        t0 = time.time()
        index = fmt._table_value_index([("big.csv", grid(10000, 3))], True)
        elapsed = time.time() - t0
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        check("the 10k-row table indexed", bool(index), f"{len(index)} key(s)")
        check("its peak RSS stays under the cap", peak < cap // 1024 ** 2,
              f"{peak:,.0f} MB peak vs {cap // 1024 ** 2:,} MB cap")
        hits = sum(len(v) for v in index.values())
        check("its hits stay linear", hits < 10_000 * 3 * 40, f"{hits} hits")
        check("it finished in bounded time", elapsed < 120, f"{elapsed:.1f}s")
    except MemoryError:
        check("the 10k-row table indexed", False,
              "MemoryError: a per-hit copy of the row labels (or a full scan "
              "per proof) is back")
    finally:
        resource.setrlimit(resource.RLIMIT_AS, (soft, hard))


def test_wanted_filter_and_shared_context_cache():
    print()
    print("== wanted filter and shared context cache keep the same verdict ==")
    tables = [("cohort.csv",
               "sample,age,cells\n"
               "control,42,10\n"
               "treated,42,20\n"
               "treated child,7,3\n"
               "treated adult,9,4\n")]
    full = fmt._table_value_index(tables, True)
    only = fmt._table_value_index(tables, True, wanted={"42"})
    check("the wanted filter materializes only the requested candidate",
          bool(only) and set(only) == {"42"}, sorted(only))
    check("the full index still carries the other values",
          bool(set(full) - set(only)), f"{len(full)} full vs {len(only)} wanted")
    row = {"number": "42", "kind": "main", "document": "m",
           "sentence": "The control cohort age was 42."}
    cache = {}
    mismatches = 0
    for hit in [h for value in only.values() for h in value]:
        want = fmt._number_proof_context_ok(row, hit)
        got = fmt._number_proof_context_ok(row, hit, context_cache=cache)
        mismatches += int(want != got)
    check("the shared context cache preserves every row-identity verdict",
          mismatches == 0, f"{mismatches} mismatch(es)")

    magnitudes = [("values.tsv", "sample\tcoverage\na\t1.2349\n"
                   "b\t-1234.125\nc\t1.2345678e-120\nd\t1.7976931348623157e308\n")]
    requested = {"1.23", "−1,234.125", "1.234568e-120", "1.79769313486232e+308", "1.24"}
    complete = fmt._table_value_index(magnitudes, True)
    filtered = fmt._table_value_index(magnitudes, True, wanted=requested)
    check("the numeric prefilter keeps rounded, grouped, and scientific spellings",
          filtered == {key: complete[key] for key in requested if key in complete}
          and set(filtered) == requested - {"1.24"}, sorted(filtered))


def main() -> int:
    test_shared_rows()
    test_linear_size()
    test_verdict_unchanged()
    test_wanted_filter_and_shared_context_cache()
    test_bounded_memory()
    print()
    if FAILS:
        print(f"FAIL: {len(FAILS)} check(s) failed: {', '.join(FAILS)}")
        return 1
    print("OK — the provenance index is linear and its proofs are unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
