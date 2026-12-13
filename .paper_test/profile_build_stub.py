#!/usr/bin/env python3
"""Stub author for `setup`'s venue-profile build (no network).

The authoring session writes a valid profile into the sandbox's `store/`; the
independent write-audit session writes an empty plan. The template profile is
read from $GENERIC_PROFILE so the stub needs no repo path of its own.
"""
import json
import os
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
_template_path = (sys.argv[1] if len(sys.argv) > 1
                  else os.environ.get("GENERIC_PROFILE", ""))
if not _template_path:
    sys.exit(3)
template = json.loads(Path(_template_path).read_text(encoding="utf-8"))
data = dict(template, id=vid, label="Scientific Reports", short="Sci Rep",
            journals=["Scientific Reports"], accepts_any_journal=False,
            journal_aliases=["Sci. Rep."], default_journal="Scientific Reports",
            default_article_type="article")
store = cwd / "store"
store.mkdir(parents=True, exist_ok=True)
(store / f"{vid}.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
(store / "README.md").write_text(
    "# Venue profiles\n\n## Shipped profiles\n\n| id | what it is |\n|---|---|\n"
    f"| `{vid}` | Scientific Reports |\n", encoding="utf-8")
(cwd / "_pipeline_done.json").write_text(json.dumps(
    {"stage": "add-venue", "status": "complete", "error": None}), encoding="utf-8")
