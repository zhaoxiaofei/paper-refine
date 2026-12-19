#!/usr/bin/env python3
"""Stub author for a journal profile whose article types omit `article`.

Models the reported BMC Sports Science, Medicine and Rehabilitation case: the
authored profile has journal-specific article-type ids (`research-article`,
`review`, `systematic-review`) and no generic `article` placeholder.
"""
import json
import re
import sys
from pathlib import Path

cwd = Path.cwd()
prompt = ((cwd / "PROMPT.md").read_text(encoding="utf-8")
          if (cwd / "PROMPT.md").is_file() else "")
if "INDEPENDENT WRITE AUDITOR" in prompt:
    (cwd / "AUDIT.json").write_text(json.dumps({"rows": [], "blocked": []}),
                                    encoding="utf-8")
    sys.exit(0)
m = re.search(r"store/([A-Za-z0-9._+-]+)\.json", prompt)
vid = m.group(1) if m else "unknown-venue"
_template_path = sys.argv[1] if len(sys.argv) > 1 else ""
if not _template_path:
    sys.exit(3)
template = json.loads(Path(_template_path).read_text(encoding="utf-8"))
base = template["article_types"][0]
types = []
for _tid, _label in (("research-article", "Research Article"),
                     ("review", "Review"),
                     ("systematic-review", "Systematic Review")):
    entry = json.loads(json.dumps(base))
    entry["id"] = _tid
    entry["label"] = _label
    types.append(entry)
data = dict(template, id=vid,
            label="BMC Sports Science, Medicine and Rehabilitation",
            short="BMC SSMR",
            journals=["BMC Sports Science, Medicine and Rehabilitation"],
            accepts_any_journal=False,
            journal_aliases=[],
            journal_patterns=[],
            default_journal="BMC Sports Science, Medicine and Rehabilitation",
            default_article_type="research-article",
            article_type="Research Article",
            article_type_id="research-article",
            article_types=types)
store = cwd / "store"
store.mkdir(parents=True, exist_ok=True)
(store / f"{vid}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
(store / "README.md").write_text(
    "# Venue profiles\n\n## Shipped profiles\n\n| id | what it is |\n|---|---|\n"
    f"| `{vid}` | BMC Sports Science, Medicine and Rehabilitation |\n",
    encoding="utf-8")
(cwd / "_pipeline_done.json").write_text(json.dumps(
    {"stage": "add-venue", "status": "complete", "error": None}), encoding="utf-8")
