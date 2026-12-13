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
# other failure so run_all.py reports it. 600 s is 2.5x the slowest documented
# suite (3-4 min); the old 1,800 s cap meant ONE straggler could add half an
# hour to a gate whose healthy wall time is minutes, and every such straggler
# was then re-run serially for another 30 minutes.
timeout_s=${PAPER_TEST_TIMEOUT:-600}
case "$timeout_s" in
    ''|*[!0-9]*) echo "PAPER_TEST_TIMEOUT must be whole seconds (got '$timeout_s')" >&2
                 exit 2 ;;
esac
# PYTHONPYCACHEPREFIX, not PYTHONDONTWRITEBYTECODE: the pipeline is ~11 MB of
# source in 33 modules, and with no bytecode to load a fresh interpreter spent
# 2.3 s of its 2.5 s startup COMPILING it (measured 2026-12-13: builtins.compile
# was 2.284 s of a 3.269 s `--help` run). Every suite starts one or more
# interpreters, so that was minutes of the gate. A shared cache directory keeps
# the checkout clean (nothing is written into the tree or into a root a suite
# copies, so no digest/pristine check sees it) while the second and later
# processes reuse the bytecode. Writes are atomic (compile-to-temp then rename),
# so concurrent suites cannot corrupt an entry.
# -u (unbuffered): a redirected stdout is block-buffered, so a suite that blocks
# for tens of minutes leaves a ZERO-BYTE log and the operator cannot tell how far
# it got.  The 2026-11-24 baseline gate hit exactly that: two suites held the run
# for an hour with empty logs.  Unbuffered output costs nothing at this volume
# and makes such a stall diagnosable.
pycache=${PAPER_TEST_PYCACHE:-$workdir/.pycache}
if command -v timeout >/dev/null 2>&1; then
    TMPDIR="$workdir/$suite" TMP="$workdir/$suite" TEMP="$workdir/$suite" \
    PYTHONPYCACHEPREFIX="$pycache" \
        timeout -k 30 "$timeout_s" \
        "$python" -u "$ws/.paper_test/$suite" >"$rundir/$suite.log" 2>&1
else
    # The cap is a documented contract; a box without `timeout` must say it is
    # not enforcing it instead of silently running unbounded (F140).
    echo "WARNING: 'timeout' is not on PATH; the ${timeout_s}s per-suite cap is NOT enforced" >&2
    TMPDIR="$workdir/$suite" TMP="$workdir/$suite" TEMP="$workdir/$suite" \
    PYTHONPYCACHEPREFIX="$pycache" \
        "$python" -u "$ws/.paper_test/$suite" >"$rundir/$suite.log" 2>&1
fi
rc=$?
end=$(date +%s)
printf '%s\n' "$rc" >"$rundir/status/$suite.rc"
printf '%s %s\n' "$start" "$end" >"$rundir/status/$suite.time"
# Bound the scratch: without this every finished suite's tree stayed on tmpfs
# until the run ended. A 365-suite run accumulated ~39 GB of /dev/shm that way
# (365 x ~107 MB), the kernel swapped it to the 90%-full ext4 and the "fast
# tmpfs" run behaved like the slow ext4 one. The tree is scratch: the durable
# evidence is the log and the two status files above. A suite deliberately
# leaves read-only evidence trees (rule 14), and a 0555 directory refuses even
# its owner's unlink, so make the tree writable first; every step is best-effort
# and silent -- a cleanup that cannot finish must not print into the run's
# output or change the suite's exit status.
if [ -z "${PAPER_TEST_KEEP_WORK:-}" ] && command -v rm >/dev/null 2>&1; then
    if command -v chmod >/dev/null 2>&1; then
        chmod -R u+rwX "$workdir/$suite" 2>/dev/null || true
    fi
    rm -rf "$workdir/$suite" 2>/dev/null || true
fi
exit "$rc"
