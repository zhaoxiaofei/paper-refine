# paper-review + paper-revise — Codex Skills for Manuscript Submissions (any venue or journal)

**Package version:** 0.38 (dynamic XFA narrow edits and the 14-character `0x`+12-hex revision
token; see CHANGELOG.md) — installed by `install_agent_tooling.sh` as the directory
`paper-skills-<YYYY-MMDD>-<commit>` (the date and short commit are recorded at install time; see
`install_agent_tooling.sh`). The version lives here, not in the skill frontmatter. If more than one
copy of this package is installed, check this line and retire the older copies: Codex registers
skills by name, so duplicate `paper-review/` or `paper-revise/` directories silently compete
with the one you edited.

Two complementary Codex skills that implement the **Sweep Pattern** workflow:
first *identify* every problem in a manuscript package exhaustively, then
*fix* the validated findings with surgical, verifiable edits — while the
originals stay read-only and nothing is ever fabricated.

```
paper-review  (identify_issues)          paper-revise  (address_issues)
SUBMISSION_DIR ──► guided_review/findings.{md,json} ──► revised/ package
            ▲                                    + CHANGELOG.md
            └── round2/new_sweeps.md ◄────────── + MANUAL_STEPS.md
                (checklist growth loop)          + REVISION_REPORT.md
```

Run inside this repository's round-based pipeline (`paper_refine_pipeline.py`), those
two steps are arms of a larger round — the round base, M rewrites, ONE review,
N revises, K integrations and a blind judge panel that pins the champion. That
round is drawn in `media/paper-refine-one-revision-round.png`, which `README.md`
embeds.

## Installation (Codex CLI or DeepSeek Harness)

### Codex CLI

```bash
# 1. Copy the two skill directories into your Codex skills folder
mkdir -p ~/.codex/skills
cp -r paper-review ~/.codex/skills/
cp -r paper-revise  ~/.codex/skills/

# 2. (Optional) point paper-review / paper-revise at your Zotero skill.
#    Edit the `ZOTERO_SKILL` line in the two SKILL.md files of the copy that is
#    actually loaded (below, `<install>` is that copy — e.g. the package
#    directory itself, since Codex discovers skills recursively):
#    <install>/paper-review/SKILL.md and <install>/paper-revise/SKILL.md
#    ZOTERO_SKILL = <path to your Zotero helper script>
#    Default: the `$ZOTERO_SKILL` environment variable set by the paper-refine
#    checkout's `./install_dependencies.sh` (normally
#    `external/openai-plugins/plugins/zotero/skills/zotero/scripts/zotero.py`
#    relative to that checkout). No machine path is baked into the skill.
#    If absent, both skills degrade gracefully to "manual verification required".
#    Reference resolution is read-only by default. paper-revise may edit a
#    citation field in its REVISED copy under the live-field rules
#    (snapshot + validation); writing to the Zotero library itself needs the
#    operator's explicit opt-in and follows rule E2's propose-then-verify
#    protocol (ONE field of ONE existing item, --last-modified auto, never a
#    create/delete/bulk edit).

# 3. Scripts are stdlib-only Python (3.9+) — nothing to pip-install.
python3 --version
```

### DeepSeek Harness (`dsh`)

`./install_agent_tooling.sh` installs the same two skills into the harness's own skills
directory as well (`$DSH_HOME/skills`, default `~/.dsh/skills`) whenever a
harness is present — `<install>` in step 2 is then
`~/.dsh/skills/paper-review/SKILL.md` (and `paper-revise`). The run does not
need `dshx` to be installed, but the `.dshx.json` provenance record it writes is
what `dshx skill update paper-review` later re-fetches from this checkout, so
the two halves stay in sync.

The same run installs the two shipped MCP servers (`docx-compare`,
`docx-converter`) into **every** dsh profile under `$DSH_HOME/profiles` as well:
it writes its own `@deepseek-ai/dsh-mcp-client` rows (installing that plugin in
a profile that lacks it) and leaves any other server the profile already has
alone. That is a native install from this checkout's server list — it never
reads or copies the Codex configuration; porting one harness's config into the
other remains a separate, opt-in tool (`scripts/install-codex-mcp.mjs`). The
Codex side gets the matching `[mcp_servers.*]` entries through `codex mcp add`
for the same two deployed copies.

The Codex half runs only when the `codex` CLI is available; the dsh half runs
when a harness is detected (its home directory or either CLI), and only its MCP
rows need the `dsh` CLI. `INSTALL_CODEX=1` / `INSTALL_DSH=1` force a half on,
`INSTALL_CODEX=0` / `INSTALL_DSH=0` skip it (e.g.
`INSTALL_DSH=0 ./install_agent_tooling.sh` installs Codex only). A harness found
without its CLI still gets the skills, and the MCP rows are reported as skipped.

The harness registers a skill by its frontmatter `name` in a FLAT directory, so
unlike the versioned Codex package there is exactly ONE copy per skill. A re-run
therefore replaces it: the previous copy is moved to
`~/.dsh/backup/<name>.<timestamp>` first, and that is the copy to restore your
`ZOTERO_SKILL` edit from. The directory is hot-reloaded — no restart.

After installation, Codex auto-discovers both skills by their descriptions and
the harness by their frontmatter `name`; no further registration is needed. If
you prefer not to install skills, use
`prompts/identify_issues.prompt.md` and `prompts/address_issues.prompt.md`
(standalone prompt fallbacks with the full sweep definitions inlined).
What changed in this audit release: `CHANGELOG.md`.

## Regression tests (shipped)

The audit findings are pinned by three runnable suites; they write only inside
`--run-dir` and exit non-zero on any failure:

```bash
python3 tests/validate_skill.py    --skill-root . --run-dir /tmp/paper_validate   # 52 checks
python3 tests/probe_regressions.py --skill-root . --run-dir /tmp/paper_probe      # 20 probes
python3 tests/probe_hardcases.py   --skill-root . --run-dir /tmp/paper_hard       # 4 hard cases
```

`validate_skill.py` covers the v0.3 audit (truncation, xlsx, numbers, acronyms,
citations, docx/rtf parsing, prompt sync); the two probe suites cover the v0.4
findings and the heuristics most likely to misfire (blank-line lists, wrapped
entries, measurement-noun noise).

Shipped scripts cover Phase-1 conversion and the M1 (acronyms), M2
(citations), M4 (numbers), M8 (term/value occurrences), M19 (abstract /
main-text / cover-letter word counts; it also subtracts legend spans) and M26
(house-style / orthographic conventions) sweeps. The remaining sweeps are
specified in `references/sweeps.md` but are not script-backed: for those, the
agent builds the enumeration table itself and every row must still be disposed.

## Usage

### Step 1 — Review (identification only)

Say one of these to Codex in the directory that contains your submission
folder:

- "Review the manuscript package in ./submission before we submit to Nature
  Biotechnology. Do not modify anything."
- "Run the pre-submission diagnostic review on ./submission."
- "identify_issues on ./non-revised"
- "…discover mode" — re-runs ONLY the discovery round against existing
  findings (hunts issue classes the checklist itself misses)

Outputs land in `./guided_review/`:

| file | content |
|---|---|
| `findings.md` | human-readable report: file inventory, sweep artifacts, findings grouped by category, per-document index, coverage table, summary |
| `findings.json` | machine-readable findings (8 fields each) + artifacts + coverage — the canonical input to paper-revise |
| `artifacts/M1_acronyms.md`, `artifacts/M2_citations.md`, `artifacts/M4_numbers.md` | enumeration tables written by the shipped scripts; the remaining M-sweeps get their tables from the agent as specified in `references/sweeps.md` (M8 occurrence tables land in `work/occurrences_*.md`) |
| `round2/` | discovery-round outputs: `findings_extra.{md,json}` (X-findings), `new_sweeps.md` (proposals), `round2_summary.md` |

### Step 2 — (optional) Validate the growth-loop proposals

`guided_review/round2/new_sweeps.md` proposes new sweeps (M37+; M18–M20 are
reserved and M21–M36 already adopted) based on what
the discovery round caught that the checklist missed. Review them, then
append the ones you accept to `references/sweeps.md` of the installed
`paper-review` copy. If that directory is read-only (typical for an installed
skill), keep the accepted text in `guided_review/round2/new_sweeps.md` and hand the
append to whoever owns the installation. M14–M17 shipped with this package were
validated exactly this way (see *Validation* below).

### Step 3 — Revise (guided fixes)

- "Apply the findings in ./guided_review to fix the submission. Never modify
  ./submission itself."
- "address_issues" (legacy name)

Outputs land in `./revised/` (originals untouched, sha256-verified):

| file | content |
|---|---|
| revised copies of your files | the same documents renamed with the package's 14-character `0x`+12-hex content-hash version token (R2; originals never mutated) |
| `CHANGELOG.md` | per finding ID: exact before → after text |
| `MANUAL_STEPS.md` | everything that needs the author: unverifiable refs, figures to regenerate, scientific-judgement wordings — each item is one row in the classified TODO table (TODO item ID, importance, author action, description); the orchestrator derives `MANUAL_TODO.csv` from it. The table lives in the run's manual-list file — `README-AUTHOR-TO-COMPLETE.md` by default (the `readme` hand-off policy), `MANUAL_STEPS.md` under the `document` or `off` policy — and the two files share ONE id space, so an id may appear in only one of them |
| `REVISION_REPORT.md` + `revision_report.json` | ledger, coverage table with evidence, placeholder list, checksum confirmation |
| `*.tracking-<baseline>.<ext>` | auxiliary difference copy for every edited `.docx`/`.tex`/`.bib` document (other formats are not tracked), tracking it against the version named by `<baseline>`: real Word tracked changes for `.docx` (the `docxcompare.sh` script / `docx-compare` MCP tool is the first choice), a `latexdiff` copy for `.tex`/`.bib`; when the real copy cannot be produced, the fallback is `<name>.logging-<baseline>.<ext>` with bracketed `[BEFORE:]`/`[AFTER:]` markers (a first-paragraph note in the .docx) — never a marker file under the `.tracking-` name. `<baseline>` is `a1` (the round base) for a rewrite/revision arm, your `self/<version-id>` member's id (`wstruct1`, `wsent1`, `a2`, …) for an integration, and `original` for the copies the orchestrator writes itself against the pristine submission |
| `work/` | A1–A9 artifacts (ledger, edit plan, propagation map, diff log, rescan) |

What the revise skill will never do: invent values, alter scientific claims
on its own initiative, silently skip a finding, modify your originals, or write
to your Zotero library without an explicit opt-in (citation-field edits in the
REVISED copy are allowed under the live-field rules and are validated against a
pre-edit snapshot).

## How it works (the Sweep Pattern)

Both skills are built on the same countermeasure to LLM attention drift:

1. **ENUMERATE** — a script (bundled, stdlib-only) lists *every* instance of
   a checkable thing: every acronym, every citation call-out, every number,
   every table column.
2. **ARTIFACT** — the enumeration lands in a table on disk. Coverage comes
   from the artifact, not from attention: a sweep with zero findings is
   invalid unless its artifact exists with every row disposed.
3. **AUDIT** — the model classifies rows one by one (OK / finding / unable).
4. **REPORT** — findings are derived only from artifact rows. One finding
   per instance: "several acronyms are undefined" is not a finding; each
   undefined acronym is.

Mechanical sweeps M1–M17 are exhaustive and mandatory, and M18 (figure-legend
lengths; always enumerated, with an optional proxy cap), M19
(abstract/main-text length plus the user's cover-letter preference) and M20
(OOXML style/formatting) always run with them, together with the adopted
M21–M24 checks, the rewrite-parity checks M25–M29 (figure-artwork/text
parity, house-style conventions, claim→evidence coverage, sibling-definition
symmetry, caption-promise parity) and the source-hierarchy reconciliation M30
(a written claim against the code/raw data that produced it), plus the
evidence-integrity checks M31–M36 (artwork/legend consistency, headline
statistic versus the correction the paper states, availability-locator
finality, figure-source-data coverage, disclosure/provenance completeness, and
Zotero refresh parity). Judgment
passes J1–J5 (scope fit, statistical rigor, overclaiming, plagiarism/AI policy,
and the J5 architecture/rewrite-class pass) are deep and prioritized — and the review
is OPEN-ENDED, so it also surfaces every prose-quality, clarity, structure and
rewrite-fixable problem the checklist does not name (anything no check owns is an
X-* finding with its own free-form class label): J3 is
claim CALIBRATION, so an overclaim and an underclaim are both findings, and the
same both-directions rule runs through the paired classes (M5 items missing or
unneeded, M21/M22 claims stronger or weaker than the evidence and the verified
locator, M27/M29 claims without pointers and printed content without a
description, a lost document and an added one). The pipeline seeds a
`CLAIM_STRENGTH.md` ledger that enumerates both directions of the
claim-strength pair, one row per claim-bearing paragraph, for disposal like any
other seeded table. `M30_hierarchy_reconciliation.md` is the source-hierarchy
seed: it pairs every written value the shipped data tables do not prove with
its candidate producer column and lists the code/config literals, so a
claim-vs-code/raw-data conflict is a row a session disposes instead of a
coincidence. A
discovery round (D0–D5) then hunts issue
classes outside the checklist, and its validated proposals grow the
checklist (M37+; M21–M36 are already adopted) for future runs.

The revision skill mirrors the discipline: an A1 ledger where every finding
ID must get exactly one row and a status (no silent skips), an edit plan
where every edit maps to a finding, P1 consistency propagation by script
(the authoritative value flows from supplementary tables → main text →
abstract → cover letter), a diff log proving locality, and a V3 full
mechanical rescan of the revised corpus.

## Validation (iteration-1, seeded-defect benchmark)

Tested on a synthetic, Nature-Biotechnology-style submission with ~24 planted defects
(corresponding-author mismatch, orphan citation, irreconcilable cell-count
total, n = 15 vs 12-patient cohort, undefined acronyms, TODO/XXX
placeholders, duplicated sentence, cover-letter title mismatch, docx
metadata leak, E. coli spike-in anomaly, missing Reporting Summary, …),
with and without the skills, graded by scripted assertions:

| eval | with skill | baseline (no skill) |
|---|---|---|
| identify seeded defects | **12/12** | 8/12 |
| apply validated findings | **16/17** | 12/17 |

- The baseline already catches *salient* defects; the skills add the
  **coverage guarantee**: 41-check coverage table, per-sweep artifacts,
  findings.json schema for machine consumption, discovery round (it caught
  the cover-letter title mismatch that no checklist item covers),
  CHANGELOG/MANUAL_STEPS/tracked-docx outputs, explicit `[AUTHOR TO
  COMPLETE]` placeholders instead of silently-left `XXX`, and script-verified
  cross-document propagation.
- The single with-skill failure (corrupted revised filenames such as
  `manuscripu.md`) was traced to an ambiguous rename rule, fixed in this
  release, and smoke-tested: basenames now stay unchanged, collisions get
  `_rev2` suffixes, originals verified byte-identical.
- M14–M17 (metadata consistency, numeric-total reconciliation, abstract
  traceability, anomaly tokens) were appended after each was validated by
  real iteration-1 instances.
- The iteration-1 eval harness and its HTML report are **not bundled** with
  this package; the numbers above are the ones recorded when the package was
  built and are not re-verifiable from these files alone.

## Package contents

```
paper-skills/
├── paper-review/
│   ├── SKILL.md                     # phases, hard rules, output spec
│   ├── references/sweeps.md         # M1–M36 + J1–J5 (source of truth)
│   ├── references/discovery.md      # D0–D5 open-ended second sweep
│   └── scripts/                     # convert_corpus, extract_{acronyms,
│                                    #   citations,numbers,occurrences},
│                                    #   count_words, evidence_names,
│                                    #   manuscript_words,
│                                    #   enumerate_conventions
├── paper-revise/
│   ├── SKILL.md                     # R0–V pipeline, hard rules
│   ├── references/ledger.md         # A1–A9 artifact specs
│   ├── references/edit_rules.md     # E1–E14, P1, C
│   ├── scripts/revision_token.py    # the 0x+12-hex content-hash version token
│   └── scripts/xfa_edit.py          # E14: datasets-only editor for dynamic XFA PDFs
├── tests/                           # validate_skill.py, probe_regressions.py,
│                                    #   probe_hardcases.py
└── prompts/                         # standalone prompt fallbacks
    ├── identify_issues.prompt.md
    └── address_issues.prompt.md
```

## Tuning

- **Venue, article type and journal**: selectable at run time — `set-venue <id>`,
  `set-article-type <id>` and `set-journal <name>` (or `setup --venue/--journal/--article-type`),
  with the rule set in `venue_profiles/<id>.json` (`venue_profiles/README.md` documents the schema,
  including the `article_types` table). The default profile is Nature Biotechnology / Nature
  Portfolio (initial submission: format-flexible, Reporting Summary required at acceptance stage),
  so the guideline-specific items in `references/sweeps.md` M5/M13 are that profile's; a custom
  profile replaces the numbers the pipeline enforces without editing the skill.
- **Zotero**: `ZOTERO_SKILL` / `ZOT_CLI` paths in both SKILL.md files, plus the
  operator's policy (`paper_refine_pipeline.py setup --zotero off|read|edit|apply`).
  Both skills resolve references read-only by default. paper-revise may edit a
  citation field in its REVISED copy (live-field rules + snapshot validation);
  library writes happen only in `apply` mode, one field of one existing item,
  under rule E2's propose-then-verify protocol. No mode creates or deletes
  library items, and paper-review never writes.
- **Fillable dynamic XFA PDFs**: `paper-revise` may edit only the live `datasets`
  packet of a dynamic XFA form under E14; ordinary PDFs, figures, PDF/A,
  AcroForm-only forms and raw-data PDFs stay read-only. `scripts/xfa_edit.py`
  lists fields, edits one or more answer leaves, and audits before/after with
  `diff`; it writes an incremental PDF update and refuses non-XFA inputs.
  These PDFs remain source-named payload exceptions, not text-token targets.
  Browser, office, Poppler and workspace-preview viewers show the static XFA
  fallback even for a valid form; only Acrobat Reader/Pro renders it.
- **Length rule** (M19, always on): the venue profile the run resolved supplies
  the limits, relaxed by that profile's own margins (run prompt and
  `venue_profiles/<id>.json`; the pipeline assumes no journal — a profile that
  declares no limit is counted with no cap). Words are
  maximal runs of non-space characters with a newline treated as space
  (`scripts/count_words.py`); over-cap sections are
  reported and compressed by removing redundancy, repeated statistics and
  non-meaning-bearing hedging only — content is never cut, a hedge that carries
  the claim's own strength stays (removing it is an overclaim, not a
  shortening), a claim is never strengthened or weakened to reach a cap,
  under-length text is never flagged, and length never gates a version.
  The cover letter's persuading part is measured against the venue profile's
  own `cover_letter` bound (a range, or a one-sided `at most N words` /
  `at least N words`; the built-in 300-500-word preference applies only when
  the profile configures no cover-letter block), and its TOTAL content is
  compared with the profile's `cover_letter.total_max` when one is configured;
  the shipped profiles set none, so that count is reported without a cap (also
  a Minor formatting item, never a gate). The default profile's venue states no
  cover-letter word limit (checked 2026-09-19), so it is a Minor formatting
  item, never a journal requirement. **M18** always enumerates figure-legend
  word counts (the venue profile requires them to respect the article type's
  limit but publishes no number); an optional `--caption-limit` proxy cap only
  changes whether an over-count legend is reported as an over-cap item.
- New sweeps you validate from `round2/new_sweeps.md` append as M37+ at the
  end of `references/sweeps.md` of the loaded copy (M18–M20 are reserved and
  M21–M36 already adopted);
  IDs are stable, never renumbered.
- **File naming**: `paper-revise` gives each revision package ONE version token: the 14-character
  `0x` + first-12-lowercase-hex content hash printed by `paper-revise/scripts/revision_token.py`
  (`0x` followed by the first 12 lowercase hex digits of SHA-256 over the sorted payload content
  digests; leading zeros are preserved and an all-digit prefix is a valid token, never a document
  identity; reports, auxiliaries and `work/` excluded, names ignored, every exact
  `-0x`+12-lowercase-hex token in contents removed before hashing anywhere except an external URL,
  so applying the token does not change it; legacy `-a`/`_v2` markers are normalized only in
  reference positions). Every editable text document carries it, replacing a trailing
  `-0x[0-9a-f]{12}` (or legacy `-a`/`_v2`) token or appended when the basename has none. An E14
  fillable dynamic XFA PDF is a binary-payload exception and keeps its submitted filename. Only a
  trailing `-0x[0-9a-f]{12}` is the token; an old seven-character hex ending is ordinary filename
  text. Letter/digit increments are withdrawn; the only other rename is the `_rev2` collision
  fallback.
