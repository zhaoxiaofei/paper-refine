#!/usr/bin/env python3
from __future__ import annotations
import importlib.util, os, sys, tempfile
from pathlib import Path

WS = Path(os.environ.get("PAPER_WS") or Path(__file__).resolve().parent.parent)
spec = importlib.util.spec_from_file_location("paperp_pw", WS / "paper_refine_pipeline.py")
np = importlib.util.module_from_spec(spec); sys.modules["paperp_pw"] = np
spec.loader.exec_module(np)

def main():
    fails = []
    def check(name, cond, detail=""):
        print(f"[{'ok ' if cond else 'FAIL'}] {name}" + (f"  -- {detail}" if detail else ""))
        if not cond: fails.append(name)
    field = ["i1", "i2"]
    agg = {
        "field": field,
        "score_rows": [
            {"sheet_target": "i1", "opponent_id": "i2", "member": "i1", "direction": "own",
             "source_judge_run": "j1", "source_judge_index": 1},
            {"sheet_target": "i2", "opponent_id": "i1", "member": "i2", "direction": "own",
             "source_judge_run": "j2", "source_judge_index": 1},
        ],
        "issue_rows": [
            {"session": "j1", "target_version": "i1", "peer_version": "i2",
             "side": "introduced", "severity": "major", "tier": "correctness",
             "check": "M03", "evidence": "the bound contradicts the table"},
            {"session": "j2", "target_version": "i2", "peer_version": "i1",
             "side": "resolved", "severity": "minor", "tier": "writing",
             "check": "J2", "evidence": "unclear phrasing"},
        ],
        "issue_census": {},
    }
    esc = np._pairwise_md_cell([{
        "side": "introduced", "severity": "major", "tier": "consistency",
        "check": "M03", "evidence": "path C:\\foo|bar\rnext"}], True)
    check("backslashes are escaped before pipes and CR is normalized",
          "C:\\\\foo\\|bar next" in esc and "\r" not in esc, repr(esc))
    m = np.pairwise_defect_matrix(agg, 1)
    check("matrix rows are directed pairs", len(m["rows"]) == 2, str(m["rows"]))
    check("matrix columns are judges", m["judges"] == ["j1", "j2"], str(m["judges"]))
    cell = m["matrix"]["i1"]["i2"]["j1"]
    check("target defect is in its cell", cell["judged"] and len(cell["defects"]) == 1,
          str(cell))
    check("a judge that did not judge the pair is marked not judged",
          m["matrix"]["i1"]["i2"]["j2"]["judged"] is False)
    with tempfile.TemporaryDirectory() as td:
        class Ctx:
            root = Path(td)
            reports_dir = Path(td)
        out = np.write_round_pairwise_defects(Ctx(), 1, agg)
        check("writer emits markdown/csv/json",
              all(p.is_file() for p in (out["markdown"], out["csv"], out["json"])),
              str(out))
        md = out["markdown"].read_text()
        check("markdown carries the judge columns and both rows",
              "target vs opponent" in md and "| j1 | j2 |" in md and "i1 vs i2" in md
              and "i2 vs i1" in md, md[:300])
        check("the cells label introduced and resolved defects T/O",
              "T: major/correctness M03" in md and "O: minor/writing J2" in md,
              md[:400])
    print()
    if fails:
        print("FAILURES: " + "; ".join(fails)); return 1
    print("ALL PAIRWISE DEFECT CHECKS PASSED"); return 0

if __name__ == "__main__":
    sys.exit(main())
