#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Adapter: produce a tracked-changes .docx with python-redlines[docxodus].

Used by paper_refine_pipeline.py when the redline backend is `redlines` (or first in
the `auto` chain). It probes the installed package instead of assuming one API,
prints which interface it used on success, and exits with

    0  wrote OUT
    2  bad arguments (including an OUT that is one of the inputs)
    4  python-redlines is not importable
    5  installed, but no supported docx redline interface was found (the names it
       did find are printed, so you can wire --redline-cmd yourself)
    6  an input file is missing or unreadable, or a partial staged output could
       not be cleared (never a traceback)

Usage: paper_redlines_adapter.py BASE.docx REVISED.docx OUT.docx
"""

import contextlib
import os
import shutil
import sys
import tempfile


def fail(msg, code):
    print(msg, file=sys.stderr)
    sys.exit(code)


def wrote(out_path):
    return os.path.exists(out_path) and os.path.getsize(out_path) > 0


def clear_out(out_path):
    """Delete OUT when a failed probe left a partial result there.

    ``wrote`` only asks whether a non-empty file exists, so a leftover OUT (a
    previous run of this adapter, another backend, an earlier attempt) made a
    backend that wrote nothing look successful: exit 0 was reported for content
    the adapter had not produced, and the same run reported exit 5 once the
    stale file was removed by hand.

    A pre-existing OUT is NOT cleared before the probes: the backend writes a
    staging file that is renamed onto OUT only on success, so a failed run keeps
    the previous valid redline. This helper is only for dropping a partial file
    a probe wrote into the staging path (see ``drop_partial``).
    """
    if not os.path.lexists(out_path):
        # `exists` is False for a broken symlink, so an OUT left as a dangling
        # link was neither refused nor cleared: the backend wrote THROUGH the
        # link and exit 0 was reported while OUT was still a symlink.
        return
    try:
        os.unlink(out_path)
    except OSError as exc:                                          # noqa: BLE001
        fail("cannot clear the stale output file %s: %s" % (out_path, exc), 6)


def write_out(out_path, data):
    """Write the redline bytes, exiting 6 instead of raising on an OSError.

    A backend that returned bytes is not yet a usable result: OUT can live in
    a read-only directory (or on a full disk), and the module's contract is
    that every failure path prints a message and exits with a documented code
    -- never a traceback.

    The bytes go to an exclusive sibling and are renamed onto OUT. Reopening
    the cleared pathname followed a symlink planted between `clear_out` and the
    write, so the redline landed in an arbitrary local file (F31); `os.replace`
    swaps the link itself and never writes through it.
    """
    tmp = None
    try:
        parent = os.path.dirname(os.path.abspath(out_path)) or "."
        fd, tmp = tempfile.mkstemp(prefix=".paper-redlines-", suffix=".tmp",
                                   dir=parent)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, out_path)
        tmp = None
    except (OSError, TypeError) as exc:
        # A str payload (a shim/older engine returning text) raised TypeError
        # out of the documented 0/2/4/5/6 contract. Map it to the same output
        # write failure code as an OSError.
        fail("cannot write output %s: %s" % (out_path, exc), 6)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def drop_partial(out_path, probe):
    """Clear OUT after a probe that failed, before the next one is tried.

    `clear_out` is not run before the probes (main stages the output and keeps a
    pre-existing OUT on failure); but a backend can write PART of the staging
    file and then raise: the bytes stayed in place, so the next probe that
    returned without writing looked successful through `wrote()` and its name
    was printed for a corrupt file it never produced (exit 0). Clearing on
    every failure path keeps the invariant -- a non-empty staged file was
    written by the probe that just ran.
    """
    if not os.path.lexists(out_path):
        return                       # the probe wrote nothing: nothing to drop
    clear_out(out_path)
    print("redlines: dropped the partial output left by %s" % probe, file=sys.stderr)


def try_engine_api(mod, base, revised, out):
    """Write OUT with the published package's engine API; True when it did.

    `python-redlines` imports as `python_redlines` and exposes
    `DocxodusEngine`/`XmlPowerToolsEngine` whose `run_redline()` RETURNS the
    redline bytes -- there is no `redlines` module and no class named
    `DocxRedlines`, so the old name probes could never match the installed
    package. The engine extracts its binary lazily; a read-only user cache (CI /
    sandboxed homes) makes that fail, so retry with a writable temp root.
    """
    for eng_name in ("DocxodusEngine", "XmlPowerToolsEngine"):
        cls = getattr(mod, eng_name, None)
        if cls is None:
            continue
        tmp_cache = None
        try:
            for use_tmp in (False, True):
                cache = None
                if use_tmp:
                    if tmp_cache is None:
                        try:
                            tmp_cache = tempfile.mkdtemp(prefix="paper-redlines-")
                        except OSError as exc:                      # noqa: BLE001
                            # No usable temporary directory (read-only TMPDIR):
                            # record the attempt and fall through to the
                            # documented exit code, never a traceback.
                            print("python_redlines.%s could not create a temporary "
                                  "cache: %s" % (eng_name, exc), file=sys.stderr)
                            continue
                    cache = tmp_cache
                try:
                    data, _stdout, _stderr = (cls(cache) if cache else cls()).run_redline(
                        "paper-refine", base, revised)
                except SystemExit as exc:
                    # A backend that calls sys.exit() must not decide the
                    # ADAPTER's exit status: `except Exception` does not catch
                    # it, so the backend's code escaped with no message.
                    print("python_redlines.%s exited via SystemExit(%s)"
                          % (eng_name, exc.code), file=sys.stderr)
                    continue
                except Exception as exc:                            # noqa: BLE001
                    print("python_redlines.%s failed: %s" % (eng_name, exc), file=sys.stderr)
                    continue
                if data:
                    # A text payload is the redline XML, not an error: encode it
                    # before the binary write. Without this a backend that
                    # returns str raised TypeError and exited 1 with a traceback.
                    if isinstance(data, str):
                        data = data.encode("utf-8")
                    # `write_out` exits via fail()/SystemExit on a write error;
                    # keep that outside the engine catch above so it still
                    # aborts with the documented output-write code.
                    write_out(out, data)
                    if wrote(out):
                        print("python-redlines:%s.run_redline" % eng_name)
                        return True
        finally:
            if tmp_cache:
                shutil.rmtree(tmp_cache, ignore_errors=True)
    return False


def main(argv):
    if len(argv) != 3:
        fail(__doc__.strip(), 2)
    base, revised, out = argv
    for path in (base, revised):
        if not os.path.isfile(path):
            fail("input file not found: %s" % path, 6)
    for path in (base, revised):
        # OUT is the file this adapter writes, never an input: an input path
        # must be refused rather than destroyed, and a successful backend
        # renames its staged output onto OUT anyway.
        if os.path.exists(out) and os.path.samefile(out, path):
            fail("refusing to use an input file as OUT: %s" % path, 2)
    # Stage the backend's output beside OUT and rename it onto OUT only after a
    # backend actually WROTE a result: clearing OUT before the import/probe
    # destroyed a valid previous redline when no engine could run (F47).
    parent = os.path.dirname(os.path.abspath(out)) or "."
    try:
        fd, stage_name = tempfile.mkstemp(prefix=".paper-redlines-stage-",
                                          suffix=".docx", dir=parent)
        os.close(fd)
        os.unlink(stage_name)                 # a backend must create it fresh
    except OSError as exc:                                          # noqa: BLE001
        fail("cannot write output %s: cannot stage a temporary beside it: %s" % (out, exc), 6)
    stage = stage_name

    def commit_stage():
        """Rename the staged redline onto OUT; every success path calls this."""
        try:
            os.replace(stage, out)
        except OSError as exc:                                      # noqa: BLE001
            # Do not leave the reserved stage file behind on a failed rename
            # (F59): the rest of the adapter has a finally for the same reason.
            with contextlib.suppress(OSError):
                os.unlink(stage)
            fail("cannot write output %s: %s" % (out, exc), 6)

    real = None
    try:
        import python_redlines as real          # the published package's name
    except ImportError:
        real = None
    except Exception as exc:                                        # noqa: BLE001
        # An installed-but-broken module used to escape as a traceback and exit
        # 1, contradicting the adapter's documented "prints a message and exits
        # with a documented code, never a traceback" contract (F105).
        fail("python_redlines is not importable: %s: %s"
             % (type(exc).__name__, str(exc).splitlines()[-1] if str(exc) else ""), 4)
    if real is not None and try_engine_api(real, base, revised, stage):
        commit_stage()
        return 0
    # Keep probing the historical `redlines` module name too: an operator may
    # supply their own shim (or the unrelated text-diff package may be present),
    # and the old class/function/CLI probes below are how those get wired.
    redlines = real
    try:
        import redlines as _legacy
    except ImportError:
        _legacy = None
    except Exception as exc:                                        # noqa: BLE001
        fail("python-redlines is not importable: %s: %s"
             % (type(exc).__name__, str(exc).splitlines()[-1] if str(exc) else ""), 4)
    if _legacy is not None:
        redlines = _legacy
    if redlines is None:
        fail("python-redlines is not importable: no module named 'python_redlines' (nor a "
             "'redlines' shim)\nInstall it with `pip install \"python-redlines[docxodus]\"`.", 4)

    _cache = {}

    def read_bytes(path):
        """Read lazily, with the handle closed again.

        The bytes form is only needed when a class rejects the path form; a
        missing/unreadable input produces our documented exit code 6 instead of
        an uncaught traceback (the old code read both files eagerly while only
        BUILDING the argument tuple).
        """
        if path in _cache:
            return _cache[path]
        try:
            with open(path, "rb") as fh:
                _cache[path] = fh.read()
        except OSError as exc:
            fail("cannot read input %s: %s" % (path, exc), 6)
        return _cache[path]

    # 1) docx-aware class API with an output method (names vary by version).
    for cls_name in ("DocxRedlines", "DocxRedline", "Redline", "Redlines"):
        cls = getattr(redlines, cls_name, None)
        if cls is None:
            continue
        obj = None
        try:
            obj = cls(base, revised)
        except SystemExit as exc:
            print("redlines.%s constructor exited via SystemExit(%s)"
                  % (cls_name, exc.code), file=sys.stderr)
            obj = None
        except Exception:                                      # noqa: BLE001
            obj = None
        if obj is None:
            # read_bytes uses the adapter's own fail() (exit 6 for an unreadable
            # input), so it stays outside the backend SystemExit catch.
            _base_bytes, _revised_bytes = read_bytes(base), read_bytes(revised)
            try:
                obj = cls(_base_bytes, _revised_bytes)
            except SystemExit as exc:
                print("redlines.%s constructor exited via SystemExit(%s)"
                      % (cls_name, exc.code), file=sys.stderr)
                obj = None
            except Exception:                                  # noqa: BLE001
                obj = None
        if obj is None:
            continue
        for meth in ("output_docx", "to_docx", "save_docx", "write_docx",
                     "render_docx", "output"):
            try:
                fn = getattr(obj, meth, None)
            except SystemExit as exc:
                print("redlines.%s.%s lookup exited via SystemExit(%s)"
                      % (cls_name, meth, exc.code), file=sys.stderr)
                continue
            except Exception:                                  # noqa: BLE001
                fn = None                                      # a property getter may compute/fail
            if not callable(fn):
                continue
            try:
                fn(stage)
            except SystemExit as exc:
                # SystemExit is a BaseException, so the `except Exception` below
                # never saw it: a backend CLASS whose output method truncated OUT
                # and then exited 1 left the partial file in place -- the exact
                # failure the `main` probe at the bottom of this module drops. A
                # clean exit (0/None) is left to the `wrote` check below.
                if exc.code not in (0, None):
                    print("redlines.%s.%s exited %s" % (cls_name, meth, exc.code),
                          file=sys.stderr)
                    drop_partial(stage, "redlines.%s.%s" % (cls_name, meth))
                    continue
            except Exception as exc:                           # noqa: BLE001
                print("redlines.%s.%s failed: %s" % (cls_name, meth, exc), file=sys.stderr)
                drop_partial(stage, "redlines.%s.%s" % (cls_name, meth))
                continue
            if wrote(stage):
                print("python-redlines:%s.%s" % (cls_name, meth))
                commit_stage()
                return 0

    # 2) module-level docx helpers.
    for fn_name in ("compare_docx", "redline_docx", "diff_docx", "docx_redline",
                    "compare_docx_files", "make_redline"):
        fn = getattr(redlines, fn_name, None)
        if not callable(fn):
            continue
        for args in ((base, revised, stage), (base, revised)):
            # A helper that exits 0/None is a CLEAN exit, not a result: the
            # `wrote` check below decides (it may have written OUT and exited).
            # Leaving `res` unbound for that path raised UnboundLocalError
            # instead of the documented probe/exit code.
            res = None
            try:
                res = fn(*args)
            except SystemExit as exc:
                # Same asymmetry as the class-method probe above: a module-level
                # helper that exits non-zero has FAILED, whatever it wrote.
                if exc.code not in (0, None):
                    print("redlines.%s exited %s" % (fn_name, exc.code), file=sys.stderr)
                    drop_partial(stage, "redlines.%s" % fn_name)
                    continue
            except Exception:                                  # noqa: BLE001
                drop_partial(stage, "redlines.%s" % fn_name)
                continue
            if isinstance(res, (bytes, bytearray)):
                write_out(stage, res)
            if wrote(stage):
                print("python-redlines:%s" % fn_name)
                commit_stage()
                return 0

    # 3) a CLI entry point inside the module.
    entry = getattr(redlines, "main", None)
    if callable(entry):
        ret = None
        try:
            ret = entry(["redlines", base, revised, stage])   # argv[0] for argparse-shaped mains
        except SystemExit as exc:
            # A backend that exits NON-ZERO is a failed probe, whatever it left
            # behind: `wrote()` only asks whether a non-empty OUT exists, so a
            # shim that truncated OUT and then exited 1 was reported as a
            # success ("python-redlines:main", exit 0) for a corrupt file. The
            # exception paths above and below already drop the partial output;
            # this one did not even look at the code.
            code = exc.code
            if code not in (0, None):
                print("redlines.main exited %s" % (code,), file=sys.stderr)
                drop_partial(stage, "redlines.main")
        except Exception as exc:                               # noqa: BLE001
            print("redlines.main failed: %s" % exc, file=sys.stderr)
            drop_partial(stage, "redlines.main")
        # A PLAIN RETURN is the other failure spelling: a shim that writes a
        # partial file and `return 1`s was accepted because only SystemExit was
        # inspected (F084). Only 0/None plus a valid DOCX may commit.
        if ret not in (0, None):
            print("redlines.main returned %s" % (ret,), file=sys.stderr)
            drop_partial(stage, "redlines.main")
        if wrote(stage):
            print("python-redlines:main")
            commit_stage()
            return 0

    names = ", ".join(sorted(n for n in dir(redlines) if not n.startswith("_")))
    try:
        if os.path.lexists(stage):
            os.unlink(stage)
    except OSError:
        pass
    fail("python-redlines is installed but no supported docx redline interface was found.\n"
         "Available names: %s\n"
         "Use `redline --redline-cmd '<json argv with {base} {revised} {out}>'` to wire your "
         "own invocation." % names, 5)
    return 5


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
