#!/usr/bin/env python3
"""Post-publication change-history summary: deterministic manifest + append-only."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("change_history_pp",
                                              WS / "paper_refine_pipeline.py")
pp = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pp
spec.loader.exec_module(pp)


class ChangeHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "root"
        self.root.mkdir()
        (self.root / "pipeline_config.json").write_text(
            json.dumps({"rounds": 1}), encoding="utf-8")
        (self.root / "non-revised").mkdir()
        (self.root / "reports").mkdir()
        (self.root / "non-revised" / "submit-demo-1-main.md").write_text(
            "# Title\n\nOld body.\n", encoding="utf-8")
        state = {"version": pp.STATE_VERSION, "runs": {},
                 "rounds": {"1": {"round": 1, "champion": "a2",
                                  "champion_rep": "a2"}},
                 "pinned": [], "log": [], "config": {"rounds": 1},
                 "judge_salt": "test-salt"}
        (self.root / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.ctx = pp.Ctx(self.root)
        self.ctx.load(need_cfg=False)
        self.counter = self.root / "agent_calls.txt"
        self.stub = self._write_stub(self.counter)

    def _write_stub(self, counter: Path, summary: str = None) -> Path:
        summary = summary if summary is not None else (
            "docs: update submission\n\n- revised the body\n")
        script = self.root / f"stub_{counter.stem}.py"
        script.write_text(
            "from pathlib import Path\n"
            f"c = Path({str(counter)!r})\n"
            "c.write_text((c.read_text() if c.exists() else '') + '1')\n"
            "p = Path.cwd() / 'change-history.md'\n"
            "with p.open('a', encoding='utf-8') as f:\n"
            f"    f.write({summary!r})\n", encoding="utf-8")
        return script

    def _configure(self, *, enabled: bool = True, cmd: Path = None) -> None:
        self.ctx._change_history = {
            "enabled": enabled,
            "cmd": [sys.executable, str(cmd or self.stub)] if enabled else None,
            "source": "test", "timeout": 10, "error": None}

    def _final_tmp(self, content: str = "# Title\n\nNew body.\n") -> Path:
        tmp = Path(tempfile.mkdtemp(prefix="change-history-final-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        (tmp / "submit-demo-2-main.md").write_text(content, encoding="utf-8")
        return tmp

    def _call(self, tmp: Path, dst: Path, renamed: int = 1):
        with contextlib.redirect_stdout(io.StringIO()):
            pp._publish_change_history_into(self.ctx, tmp, dst, renamed)

    def test_agent_appends_to_history_and_touches_nothing_else(self):
        self._configure()
        tmp = self._final_tmp()
        before = {p.name: pp.sha256_file(p) for p in tmp.iterdir() if p.is_file()}
        dst = self.root / "corpus_demo-0xabc"
        self._call(tmp, dst)
        after = {p.name: pp.sha256_file(p) for p in tmp.iterdir() if p.is_file()}
        self.assertEqual(after, before)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        history = (self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).read_text(
            encoding="utf-8")
        self.assertTrue(history.startswith(pp.CHANGE_HISTORY_TITLE))
        self.assertIn("paper-refine change-history: corpus=", history)
        self.assertIn("docs: update submission", history)
        self.assertTrue(self.counter.read_text().startswith("1"))
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "appended")
        self.assertEqual(report["changed_files"], 1)
        self.assertTrue(report["agent"]["ok"])
        manifest = (self.root / "reports" / "change_history" /
                    "CHANGE_MANIFEST.md").read_text(encoding="utf-8")
        self.assertIn("submit-demo-2-main.md", manifest)
        self.assertIn("submit-demo-1-main.md", manifest)
        self.assertIn("text changed", manifest)

    def test_append_only_preserves_previous_history_and_is_idempotent(self):
        self._configure()
        previous = self.root / "corpus_demo-0xabc"
        previous.mkdir()
        old = "# Change history\n\n## previous entry\n\nkept.\n"
        (previous / pp.CHANGE_HISTORY_FILENAME).write_text(
            old, encoding="utf-8")
        tmp = self._final_tmp()
        self._call(tmp, previous)
        history_file = self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME
        history = history_file.read_text(encoding="utf-8")
        self.assertTrue(history.startswith(old))
        self.assertIn("docs: update submission", history)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertEqual(self.counter.read_text(), "1")
        # A repeat publication of the same final bytes sees the marker and does
        # not call the agent again.
        next_tmp = self._final_tmp()
        self._call(next_tmp, tmp)
        self.assertEqual(history_file.read_text(encoding="utf-8"), history)
        self.assertFalse((next_tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertEqual(self.counter.read_text(), "1")
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "reused")

    def test_legacy_history_in_staged_corpus_is_migrated_and_removed(self):
        self._configure()
        tmp = self._final_tmp()
        old = "# Change history\n\nlegacy.\n"
        (tmp / pp.CHANGE_HISTORY_FILENAME).write_text(old, encoding="utf-8")
        dst = self.root / "corpus_demo-0xabc"
        self._call(tmp, dst)
        sibling = self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME
        history = sibling.read_text(encoding="utf-8")
        self.assertTrue(history.startswith(old))
        self.assertIn("docs: update submission", history)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())

    def test_off_preserves_history_and_does_not_call_agent(self):
        self._configure(enabled=False)
        previous = self.root / "corpus_demo-0xabc"
        previous.mkdir()
        old = "# Change history\n\nprevious.\n"
        (previous / pp.CHANGE_HISTORY_FILENAME).write_text(
            old, encoding="utf-8")
        tmp = self._final_tmp()
        self._call(tmp, previous)
        self.assertEqual(
            (self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).read_text(
                encoding="utf-8"),
            old)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertFalse(self.counter.exists())
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "off")
        self.assertTrue(report["preserved"])

    def test_agent_overwrite_falls_back_without_losing_old_history(self):
        bad = self.root / "bad_overwrite.py"
        bad.write_text(
            "from pathlib import Path\n"
            "(Path.cwd() / 'change-history.md').write_text('oops', encoding='utf-8')\n",
            encoding="utf-8")
        self._configure(cmd=bad)
        previous = self.root / "corpus_demo-0xabc"
        previous.mkdir()
        old = "# Change history\n\nprevious.\n"
        (previous / pp.CHANGE_HISTORY_FILENAME).write_text(
            old, encoding="utf-8")
        tmp = self._final_tmp()
        self._call(tmp, previous)
        history = (self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).read_text(
            encoding="utf-8")
        self.assertTrue(history.startswith(old))
        self.assertNotIn("oops", history)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertIn("docs: update 1 submission file(s)", history)
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "fallback")
        self.assertTrue(report["fallback"])
        self.assertIn("append-only", report["agent"]["error"])

    def test_no_backend_skips_without_creating_or_removing_history(self):
        self.ctx._change_history = {
            "enabled": True, "cmd": None, "source": "unavailable",
            "timeout": 10, "error": "no backend"}
        tmp = self._final_tmp()
        dst = self.root / "corpus_demo-0xabc"
        self._call(tmp, dst)
        self.assertFalse((tmp / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertFalse((dst / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertFalse(
            (self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).exists())
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "skipped")
        self.assertIn("no backend", report["error"])
        self.assertFalse(self.counter.exists())
        previous = self.root / "corpus_demo-0xabd"
        previous.mkdir()
        old = "# Change history\n\nprevious.\n"
        (previous / pp.CHANGE_HISTORY_FILENAME).write_text(
            old, encoding="utf-8")
        tmp2 = self._final_tmp()
        self._call(tmp2, previous)
        self.assertEqual(
            (self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).read_text(
                encoding="utf-8"),
            old)
        self.assertFalse((tmp2 / pp.CHANGE_HISTORY_FILENAME).exists())
        report = json.loads(
            (self.root / "reports" / "change_history.json").read_text())
        self.assertEqual(report["status"], "skipped")
        self.assertFalse(self.counter.exists())

    def test_setup_moves_state_bookkeeping_out_of_non_revised(self):
        src = self.root / "setup_source"
        src.mkdir()
        (src / "manuscript.md").write_text(
            "# Title\n\nBody.\n", encoding="utf-8")
        state_files = {
            "README-AUTHOR-TO-COMPLETE.md": "\n".join(
                ["# Author to complete", "", "TODO item ID | severity | scope | "
                 "author_action | description"]),
            "MANUAL_TODO.csv": (
                "TODO item ID,importance,author_action,description\n"
                "T-001,major,fill,TODO item"),
            "change-history.md": "# Change history\n\nold.\n",
            "CHANGELOG.md": "old changelog\n",
            "paper-refine.config.json": json.dumps(
                {"venue": "generic", "journal": "Test Journal"}),
        }
        for name, text in state_files.items():
            (src / name).write_text(text, encoding="utf-8")
        # A pre-rename evidence area is still read-only evidence even when a
        # file inside it carries a bookkeeping name; setup must not move it out
        # before the area migration.
        (src / "raw_data").mkdir()
        (src / "raw_data" / "measurements.csv").write_text(
            "x,y\n1,2\n", encoding="utf-8")
        (src / "raw_data" / "CHANGELOG.md").write_text(
            "author evidence\n", encoding="utf-8")
        (src / "human_review_feedback").mkdir()
        (src / "human_review_feedback" / "reviewer.txt").write_text(
            "review\n", encoding="utf-8")
        (src / "human_review_feedback" / "MANUAL_TODO.csv").write_text(
            "TODO item ID,importance,author_action,description\n"
            "T-002,major,fill,evidence\n", encoding="utf-8")
        (src / "llm_review_feedback").mkdir()
        (src / "llm_review_feedback" / "change-history.md").write_text(
            "evidence history\n", encoding="utf-8")
        root = self.root / "setup_root"
        env = {k: v for k, v in os.environ.items() if k not in (
            "PAPER_VENUE", "PAPER_DEFAULT_VENUE", "PAPER_JOURNAL",
            "PAPER_ARTICLE_TYPE", "PAPER_INFER_AGENT_CMD",
            "PAPER_PROFILE_AGENT_CMD")}
        proc = subprocess.run(
            [sys.executable, str(WS / "paper_refine_pipeline.py"), "setup",
             "--source", str(src), "--root", str(root), "--rounds", "1",
             "--venue", "generic", "--auto-journal", "off"],
            capture_output=True, text=True, env=env, timeout=180)
        text = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, 0, text[-800:])
        nonrev = root / "non-revised"
        excluded = root / "reports" / pp.SOURCE_EXCLUDED_DIRNAME
        for name in ("README-AUTHOR-TO-COMPLETE.md", "MANUAL_TODO.csv",
                     "change-history.md", "CHANGELOG.md",
                     "paper-refine.config.json"):
            self.assertFalse((nonrev / name).exists(), name)
            self.assertTrue((excluded / name).is_file(), name)
        self.assertTrue((nonrev / "README-DIRECTORY-STRUCTURE.md").is_file())
        self.assertTrue(
            (nonrev / "README-AUTHOR-PROVIDED-INSTRUCTION.xml").is_file())
        for rel in ("raw-data/measurements.csv", "raw-data/CHANGELOG.md",
                    "human-review-feedback/reviewer.txt",
                    "human-review-feedback/MANUAL_TODO.csv",
                    "llm-review-feedback/change-history.md"):
            self.assertTrue((nonrev / rel).is_file(), rel)
        for rel in ("raw_data/measurements.csv", "raw_data/CHANGELOG.md",
                    "human_review_feedback/MANUAL_TODO.csv",
                    "llm_review_feedback/change-history.md"):
            self.assertFalse((excluded / rel).exists(), rel)
        self.assertEqual(
            (root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME).read_text(
                encoding="utf-8"),
            state_files["change-history.md"])
        state = json.loads((root / "state.json").read_text(encoding="utf-8"))
        self.assertIn("README-AUTHOR-TO-COMPLETE.md",
                      state.get("source_state_excluded") or [])

    def test_counter_keys_keep_figure_and_table_numbers(self):
        orig = self.root / "old_package"
        final = self.root / "final_package"
        orig.mkdir()
        final.mkdir()
        (orig / "submit-Table-1-main.md").write_text("a", encoding="utf-8")
        (final / "submit-Table-2-main.md").write_text("b", encoding="utf-8")
        (orig / "submit-Figure-1-main.md").write_text("c", encoding="utf-8")
        (final / "submit-Figure-2-main.md").write_text("d", encoding="utf-8")
        changes, _orig_files, _final_files, _errors = \
            pp._change_history_changes(orig, final)
        observed = {(c["kind"], c["base_rel"], c["final_rel"])
                    for c in changes}
        self.assertEqual(observed, {
            ("added", None, "submit-Table-2-main.md"),
            ("removed", "submit-Table-1-main.md", None),
            ("added", None, "submit-Figure-2-main.md"),
            ("removed", "submit-Figure-1-main.md", None)})

    def test_manifest_says_comparison_unavailable_without_pristine(self):
        tmp = self._final_tmp()
        self.ctx.pristine = self.root / "missing-pristine"
        text, data = pp._change_history_manifest(
            self.ctx, tmp, tmp, "abc", 0)
        self.assertIn("Submission-file comparison unavailable", text)
        self.assertNotIn("No submission-file content differs", text)
        self.assertTrue(data["errors"])

    def test_cli_default_on_and_off(self):
        parser = pp.build_parser()
        default = parser.parse_args(["decide", "--root", str(self.root)])
        self.assertIsNone(default.change_history)
        off = parser.parse_args(
            ["decide", "--root", str(self.root), "--no-change-history"])
        self.assertFalse(off.change_history)
        on = parser.parse_args(
            ["run-decide", "--root", str(self.root), "--change-history",
             "--change-history-timeout", "42"])
        self.assertTrue(on.change_history)
        self.assertEqual(on.change_history_timeout, 42)

    def test_empty_withheld_record_is_not_reported(self):
        self.ctx.state["runs"]["r1_champion_audit"] = {
            "id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
            "champion_withheld": {}}
        lines, withheld = pp._change_history_check_lines(self.ctx, 1)
        self.assertIsNone(withheld)
        self.assertFalse(any("withheld" in line for line in lines))

    def test_withheld_line_survives_check_line_cap(self):
        runs = self.ctx.state["runs"]
        for i in range(20):
            runs[f"r1_a{i}_revise"] = {
                "id": f"r1_a{i}_revise", "kind": "revise", "round": 1,
                "summary": {"findings_total": 1, "fixed": 1}}
        runs["r1_champion_audit"] = {
            "id": "r1_champion_audit", "kind": "champion_audit", "round": 1,
            "champion_withheld": {"reason": "repair introduced a regression"}}
        lines, withheld = pp._change_history_check_lines(self.ctx, 1)
        self.assertEqual(len(lines), 20)
        self.assertTrue(any("candidate withheld" in line for line in lines))
        self.assertEqual(withheld.get("reason"),
                         "repair introduced a regression")

    def test_config_defaults_on_and_uses_recorded_judge_backend(self):
        from types import SimpleNamespace
        ctx = SimpleNamespace(state={
            "judge_provider": {"judge_argv": ["stub-agent", "--flag"]},
            "run_policy": {}})
        cfg = pp.change_history_config_from_args(
            SimpleNamespace(change_history=None), ctx)
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["cmd"], ["stub-agent", "--flag"])
        self.assertEqual(cfg["source"], "judge_provider.judge_argv")
        cfg_off = pp.change_history_config_from_args(
            SimpleNamespace(change_history=False), ctx)
        self.assertFalse(cfg_off["enabled"])

    def test_config_skips_reconstruction_when_producer_model_was_ignored(self):
        from types import SimpleNamespace
        from unittest import mock
        ctx = SimpleNamespace(state={
            "judge_provider": {
                "producer": "/custom/agent", "producer_harness": "dsh",
                "producer_model": "deepseek-flash", "judge_argv": None},
            "run_policy": {"agent_harness": "dsh",
                           "agent_model": "deepseek-flash",
                           "agent_model_ignored": "--agent-cmd"}})
        called = []
        with mock.patch.object(
                pp, "resolve_agent_model_cmd",
                lambda *a, **k: called.append((a, k)) or ["RECONSTRUCTED"]):
            cfg = pp.change_history_config_from_args(
                SimpleNamespace(change_history=None), ctx)
        self.assertIsNone(cfg["cmd"])
        self.assertEqual(cfg["source"], "unavailable")
        self.assertFalse(called)

    def test_change_history_is_bookkeeping_and_skills_agree(self):
        self.assertTrue(pp.is_bookkeeping_name("change-history.md"))
        self.assertFalse(
            pp.is_bookkeeping_name_version("change-history.md", 4))
        self.assertFalse(pp.is_source_state_bookkeeping(
            "README-AUTHOR-PROVIDED-INSTRUCTION.xml"))
        self.assertFalse(pp.is_source_state_bookkeeping(
            "README-DIRECTORY-STRUCTURE.md"))
        self.assertTrue(pp.is_source_state_bookkeeping(
            "README-AUTHOR-TO-COMPLETE.md"))
        self.assertTrue(pp.is_source_state_bookkeeping(
            "paper-refine.config.json"))
        self.assertTrue(pp.is_source_state_bookkeeping(
            pp.FINAL_CLEAN_CHANGE_HISTORY_NAME))
        self.assertTrue(pp.is_source_state_bookkeeping("corpus.readme.md"))
        for rel in ("paper-skills/paper-review/scripts/convert_corpus.py",
                    "paper-skills/paper-revise/scripts/revision_token.py"):
            spec2 = importlib.util.spec_from_file_location(
                "ch_bk_" + Path(rel).stem, WS / rel)
            mod = importlib.util.module_from_spec(spec2)
            sys.modules[spec2.name] = mod
            spec2.loader.exec_module(mod)
            self.assertTrue(mod.BOOKKEEPING_NAME_RE.match("change-history.md"))

    def test_publish_final_clean_appends_history_before_readme_and_zip(self):
        self._configure()
        winner = self.root / "round1_winner"
        winner.mkdir()
        (winner / "submit-demo-2-main.md").write_text(
            "# Title\n\nNew body.\n", encoding="utf-8")
        pin_digest = pp.manifest_digest(pp.corpus_dir_manifest(winner))
        final = {"stored": {"winner_dir": "round1_winner", "champion": "a2",
                            "round": 1},
                 "pin": {"id": "r1_a2", "digest": pin_digest}}
        with contextlib.redirect_stdout(io.StringIO()):
            result = pp.publish_final_clean(self.ctx, final, True, "")
        published = Path(str(result.get("path") or ""))
        self.assertTrue(published.is_dir(), str(result))
        history = self.root / pp.FINAL_CLEAN_CHANGE_HISTORY_NAME
        self.assertTrue(history.is_file())
        self.assertIn("docs: update submission", history.read_text())
        self.assertFalse((published / pp.CHANGE_HISTORY_FILENAME).exists())
        self.assertEqual(
            pp.manifest_digest(pp.corpus_dir_manifest(published)),
            result["digest"])
        self.assertNotIn(
            pp.CHANGE_HISTORY_FILENAME,
            pp.prefix_submission_set(published)["files"])
        readme = (published / "README-DIRECTORY-STRUCTURE.md").read_text(
            encoding="utf-8")
        self.assertNotIn(pp.CHANGE_HISTORY_FILENAME, readme)
        zip_path = Path(str((result.get("zip") or {}).get("path") or ""))
        self.assertTrue(zip_path.is_file())
        with zipfile.ZipFile(zip_path) as zf:
            names = zf.namelist()
        self.assertNotIn(
            f"{published.name}/{pp.CHANGE_HISTORY_FILENAME}", names)
        sub_zip = Path(str((result.get("submission_zip") or {}).get("path") or ""))
        if sub_zip.is_file():
            with zipfile.ZipFile(sub_zip) as zf:
                sub_names = zf.namelist()
            self.assertNotIn(pp.CHANGE_HISTORY_FILENAME, sub_names)


if __name__ == "__main__":
    unittest.main(verbosity=2)
