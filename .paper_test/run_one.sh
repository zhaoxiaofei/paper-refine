#!/bin/sh
# Run ONE suite the way `run_all.py` runs it — in its own TMPDIR, with its own
# log, status and timing files. Called by the GNU-parallel engine and by the
# built-in Python engine, so both produce identical evidence.
#
#   run_one.sh <suite.py>            environment:
#     PAPER_TEST_RUNDIR   directory for <suite>.log, status/<suite>.rc and
#                       status/<suite>.time
#     PAPER_TEST_WORKDIR  base for the per-suite TMPDIR tree (defaults to
#                       $PAPER_TEST_RUNDIR/tmp); run_all.py points it at tmpfs
#     PAPER_TEST_WS       the tree under test (defaults to this script's parent)
#     PAPER_TEST_PYTHON   interpreter (defaults to python3)
#
# Exit status is the suite's own, so a caller that does not read the .rc file
# still gets the truth (GNU parallel's joblog, `xargs -p`, a bare `sh -c`).
set -u

suite=$1
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ws=${PAPER_TEST_WS:-$(dirname -- "$here")}
rundir=${PAPER_TEST_RUNDIR:-$(dirname -- "$here")}
python=${PAPER_TEST_PYTHON:-python3}
# The suites are I/O-bound, so run_all.py puts these trees on tmpfs when it can;
# a standalone run_one.sh keeps the historical <rundir>/tmp.  Only `mkdir` is
# used here: F140 runs this script with a PATH carrying just the few tools it
# needs (dirname, date, mkdir, timeout).
workdir=${PAPER_TEST_WORKDIR:-$rundir/tmp}

mkdir -p "$workdir/$suite" "$rundir/status"
start=$(date +%s)
# A per-suite cap: one hung suite used to block the whole gate forever (the
# 2026-11-30 audit had suites at 1,427 s and one that never finished). The
# caller can override it; the TIMEOUT exit code (124) is recorded like any
# other failure so run_all.py reports it.
timeout_s=${PAPER_TEST_TIMEOUT:-1800}
case "$timeout_s" in
    ''|*[!0-9]*) echo "PAPER_TEST_TIMEOUT must be whole seconds (got '$timeout_s')" >&2
                 exit 2 ;;
esac
# PYTHONDONTWRITEBYTECODE: N suites importing the pipeline concurrently all try to
# write the same __pycache__ entry; that is safe, but the tree stays clean (and the
# parallel run a little quieter) if nobody writes it.
# -u (unbuffered): a redirected stdout is block-buffered, so a suite that blocks
# for tens of minutes leaves a ZERO-BYTE log and the operator cannot tell how far
# it got.  The 2026-11-24 baseline gate hit exactly that: two suites held the run
# for an hour with empty logs.  Unbuffered output costs nothing at this volume
# and makes such a stall diagnosable.
if command -v timeout >/dev/null 2>&1; then
    TMPDIR="$workdir/$suite" TMP="$workdir/$suite" TEMP="$workdir/$suite" \
    PYTHONDONTWRITEBYTECODE=1 \
        timeout -k 30 "$timeout_s" \
        "$python" -u "$ws/.paper_test/$suite" >"$rundir/$suite.log" 2>&1
else
    # The cap is a documented contract; a box without `timeout` must say it is
    # not enforcing it instead of silently running unbounded (F140).
    echo "WARNING: 'timeout' is not on PATH; the ${timeout_s}s per-suite cap is NOT enforced" >&2
    TMPDIR="$workdir/$suite" TMP="$workdir/$suite" TEMP="$workdir/$suite" \
    PYTHONDONTWRITEBYTECODE=1 \
        "$python" -u "$ws/.paper_test/$suite" >"$rundir/$suite.log" 2>&1
fi
rc=$?
end=$(date +%s)
printf '%s\n' "$rc" >"$rundir/status/$suite.rc"
printf '%s %s\n' "$start" "$end" >"$rundir/status/$suite.time"
exit "$rc"
