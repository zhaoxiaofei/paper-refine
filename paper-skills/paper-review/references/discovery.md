# Discovery Round D0–D5 — paper-review (Phase 3)

Purpose: the standard review runs fixed sweeps M1–M36 and judgment passes
J1–J5. Those are finite lists — the checklist itself can be incomplete. This
round is the guided review's OPEN-ENDED second sweep: it reads the review's own
findings and artifacts (so it is NOT the cold-start review) and hunts for ANY
problem the first pass missed, including prose quality, clarity, register,
structure and every issue a rewrite could fix, not only issue CLASSES the
checklist does not cover. File every such problem as an X-* finding with its own
free-form class label.

It cannot prove completeness; its deliverables are (a) executed checks for
uncovered classes, (b) new findings with IDs `X-*`, and (c) proposed new
sweeps that improve the next checklist run. Run it only AFTER the standard
Phase 2 sweeps.

**Inputs:**
- `SUBMISSION_DIR` = the reviewed directory (default `./non-revised`)
- `PRIOR` = `./guided_review/findings.json` (canonical prior findings; also
  `./guided_review/findings.md`)
- `WORK` = `./guided_review/work` — converted corpus from the prior run. REUSE a converted file only
  when you have established it is FRESH for the current `SUBMISSION_DIR`: its source exists, and the
  source's size/mtime (or hash, when the converter recorded one) matches what the converted text was
  made from. A file that is missing, changed, or cannot be shown fresh is reconverted before any
  finding is judged; when freshness cannot be established for the corpus, reconvert all of it.
  Applying prior findings and prior extracted text to changed source bytes is a stale-evidence
  error, not a shortcut.
- `OUT2` = `./guided_review/round2` (create it; ALL outputs here)

If PRIOR is missing, STOP and tell the user to run the standard review first.

**Hard rules (unchanged):** identification only — never edit submission files;
never invent; unresolvable → status exactly `unresolvable` (put the manual
verification instruction in the manual-verification list, not in the enum cell);
unverifiable guideline rule → `guideline-dependent`; no silent skips — every
enumerated item gets a disposition; one finding per instance; prefer scripts
over attention. The orchestrator verifies the phase's deliverables as a
contract — see "The orchestrator's contract" at the end of this file.

## D0 — Dedup base

PRIOR was produced against an earlier state of the corpus: confirm from `WORK`
that every finding's cited location still exists in the CURRENT source before
using it as a dedup key or a "already known" verdict. From PRIOR build two
indexes (`OUT2/known_index.md`):
- **KNOWN-CLASSES**: the 41 check IDs (M1–M36, J1–J5) with one-line descriptions.
- **KNOWN-INSTANCES**: every prior finding as `id | class | location | evidence quote`.

Anything matching a KNOWN-INSTANCE (same class + same location + same
substance) is NOT reportable — it is already known. Same location, different
substance → reportable, with a "related to F-xxx" note.

## D1 — Checklist gap analysis (artifact: `OUT2/gap_table.md`)

For EACH category 0–5, enumerate issue types an editor/reviewer/copyeditor
could encounter. Mark each row COVERED (by which check ID) or UNCOVERED.

Seed the table with these, then extend well beyond them (target ≥25 rows
total; if you stall, ask "what else?" twice more before stopping):

- author lists / affiliations / ORCID consistent across title page, cover letter, manuscript?
- Reporting Summary answers consistent with the manuscript (n, tests, replication)?
- figure files actually match their legends (panel count, axis labels)?
- methods-ordering conventions; Results-statement order matches figure order?
- supplementary file naming consistent with call-outs?
- statistics reported identically in text, legends, and tables?
- cover letter addressed to the right journal? References the right manuscript title?
- manuscript title identical on title page, header, cover letter, abstract page?
- keywords/subject terms present where the journal wants them?
- blinding/ethics statements where a reviewer would demand them?
- data-availability links resolvable (format check, not fetch)?
- figure resolution/dimension signals in filenames or metadata?
- funding numbers and grant IDs consistent with acknowledgements?
- reference list cut off mid-entry? Trailing placeholder entries?
- abbreviation list present if the journal requests one?
- is a convention applied in one place and not another (spelling, hyphenation,
  preverb forms, term families) that M26's family list does not name?
- does any scope's reading order still carry a rewrite-class cost that J5's
  architecture rows do not name?
- does any KNOWN-CLASS read only ONE direction of a two-sided defect? A claim
  can be too strong or too weak (calibration), content can be lost or invented,
  an item can be missing or unneeded, a claim can carry no pointer or a printed
  item no description, an availability claim can outrun or undersell its
  locator, a document can be dropped or added. For every class whose fixed
  definition names one direction, the missing direction is a gap row (and a
  probe) until a run has reported both.

The rows are questions about issue CLASSES, not instances — instances come
from probes.

## D2 — Probe design (artifact: `OUT2/probes.md`)

Convert every UNCOVERED gap row into a concrete, executable probe: a question
that can be answered by inspecting enumerated evidence from the corpus, with
the exact files/regions to inspect and the extraction to run (script where
possible). Each probe row: probe ID (P2-001…) | gap row | question | evidence
source | status (pending/executed/unable — reason). A gap row that cannot be
converted into a probe is itself a finding class ("analysis limitation"),
recorded, not silently dropped.

## D3 — Probe execution & anomaly hunting (artifact: `OUT2/probe_results.md`)

Execute every probe. Additionally run open-ended anomaly hunts over the
corpus, because unknown unknowns resist checklisting:

- **Expected-but-absent**: values/labels the manuscript's own logic requires
  but that never appear (e.g., a two-group comparison never reporting a test;
  an n stated for one cohort but absent for the other; an error bar defined
  for some panels but not others).
- **Present-but-unexpected**: tokens appearing where they shouldn't (numbers
  inside prose that duplicate table entries inconsistently; internal review
  language; a paragraph that answers a reviewer question from an old round).
- **Boundary probes**: first/last lines of every section; every heading;
  every figure legend's first and last sentence (these carry structural
  information and are disproportionately error-prone).

Record EVERY probe result with a disposition — a probe that found nothing
records "no anomalies — checked: <locations>". Probes are judgment work, but
their coverage is still enumerated.

## D4 — New findings (outputs: `OUT2/findings_extra.md` + `findings_extra.json`)

A discovery finding needs a locatable text or artifact, evidence and a reader cost, but it is
NOT required to match a recorded class or rule: file prose-quality, clarity, register,
structure and rewrite-fixable issues too. Do not invent a structural requirement: a sentence
that reports a fact, number, definition, method or limitation is content; it is not an orphan
merely because it has no subheading or reads like a table row. A genuine cohesion/placement
finding names the reader-facing break and proposes a CONNECT or RELOCATE fix -- never deletion
of the fact (shared rule D8). The `check` label may be any free-form class name.

Every new issue found gets an `X-001`… ID (separate namespace from `F-*`, so
paper-revise can merge both without collisions), formatted exactly like a
standard finding (location, category, check = your own free-form class label,
severity, evidence quote, explanation, status). Dedup per D0. Related prior
findings get the "related to F-xxx" note.

## D5 — New-sweep proposals (output: `OUT2/new_sweeps.md`)

For every issue CLASS that recurred or that a probe caught only by accident,
write a proposed sweep definition in the exact format of sweeps.md (purpose ·
enumeration procedure · artifact columns · finding rules) so the next review
run catches it mechanically:

```
## M<N> — <name> (proposed)          # N = the next free id (proposals start at M37)
**Purpose:** ...
**Enumeration:** <script or manual procedure — must be enumerable>
**Artifact:** M<N>_<slug>.md: <columns>
**Finding rules:** one per instance, listed
```

Number proposals continuing from the highest existing sweep number. M18
(figure-legend length, always enumerated with an optional proxy cap), M19
(abstract/main-text length plus the user's cover-letter preference) and M20
(OOXML style/formatting uniformity, enumerated by the pipeline's code-side scan)
are reserved and defined in `sweeps.md`; M21–M24 were adopted from earlier
discovery rounds, M25–M29 are the rewrite-parity checks (artwork/text
parity, house-style conventions, claim→evidence coverage, sibling-definition
symmetry, caption-promise parity), M30 is the source-hierarchy
reconciliation (a written claim against the code/raw data that produced it), and M31–M35
are the EVIDENCE-INTEGRITY checks (artwork-versus-legend consistency, a headline
statistic against the correction the paper states, availability-locator finality,
figure-source-data coverage, disclosure/provenance completeness), and M36 is the
Zotero live-field refresh parity check (a stale citation marker or bibliography
order a Word/Zotero refresh would rewrite).
Proposals therefore start at M37.
These are PROPOSALS: the user validates them; only validated ones get
appended to `references/sweeps.md`. This is the feedback loop — no static
checklist can be complete, but each discovered miss converts into a permanent
mechanical check, so the checklist converges toward exhaustiveness across
runs instead of pretending completeness on day one.

## Round-2 output summary (`OUT2/round2_summary.md`)

Counts: gap rows (covered/uncovered), probes (executed/clean/findings/unable),
X-findings by category/severity, proposed sweeps. Manual-verification list.
Statement of what this round could NOT check (honest limits).

## The orchestrator's contract (what is verified)

The pipeline reads the D0–D5 deliverables and REFUSES the review (under the
default `--strict-artifacts on`; a warning under `--strict-artifacts off`, and
a gating residual for `decide --residual-gate`) when any of the following is
missing or unfulfilled. Everything below is structural — the truth of a
disposition stays the auditor's and the revisers' job:

- `OUT2/known_index.md` — non-empty, and names both ends of the frozen class
  range (M1 and J5) as whole tokens: the dedup base must include the classes it
  excludes.
- `OUT2/gap_table.md` — at least 25 class rows, EACH marked COVERED (by which
  check) or UNCOVERED, and at least one UNCOVERED row: the two-sided-defect
  seed alone is a standing gap until both directions have been reported, and so
  are the D3 anomaly hunts.
- `OUT2/probes.md` — one probe (`P2-…`) or a recorded analysis limitation for
  EVERY uncovered gap row; every probe row carries its status (`pending` /
  `executed` / `unable` — reason).
- `OUT2/probe_results.md` — one disposition for every declared probe: no
  `pending` rows; a clean probe reads `no anomalies — checked: <locations>`
  (the locations are required); an `unable` probe states why it could not be
  executed.
- `OUT2/findings_extra.json` — the standard finding shape for every `X-*` row
  (unique id, location, category 0–5, check = your own free-form class label,
  severity, evidence quote, explanation). D0's dedup rule is also checked
  mechanically: an X row whose line and excerpt match a frozen `F-*` row is
  reported as a likely duplicate (same class+location+substance is not
  reportable).
- `OUT2/new_sweeps.md` — sweeps.md-shaped proposals (`## M<NN> — <name>` with
  Purpose, Enumeration, Artifact and Finding rules) numbered from M37, with no
  duplicate ids; or an explicit statement that there were no proposals (and
  why) — a bare `# none` is refused. The operator adopts validated proposals
  with `paper_refine_pipeline.py adopt-sweep --proposals guided_review/round2/new_sweeps.md`
  (`--yes` writes them into `references/sweeps.md`).
- `OUT2/round2_summary.md` — the round's counts (gap rows, probes, X-findings,
  proposed sweeps); a missing honest-limits statement is reported as a WARNING
  (the round's counts are the hard failure, and the auditor reads the limits).

Continuity is enforced too: every sweep id the PREVIOUS round proposed
(`prior_round/new_sweeps.md`) must be re-probed or explicitly dispositioned
("prior proposal M37: no instances in base/") in this round's round-2
artifacts — a proposed class must not vanish between rounds; that is how it
converges into a mechanical check.

Downstream parity is enforced in two different directions:

- the integration stage is NOT blind, so the same frozen `X-*` list (verbatim
  `findings_extra.{json,md}`) is handed to it; its own ledger must reconcile
  every X id (ported / kept-base / an explicit no-donor-fix row), and a
  disposition the auditor DROPPED is not in force and is never scored;
- the judge panel is COMPLETELY blind to the sources of a package (no other
  session's findings, no round, no producing agent), so it is NEVER handed this
  list: each judge re-derives its own bounded discovery pass over every side
  (the target and every opponent, the same candidates and depth) and scores any
  X-class difference as a normal row in the tier the shared defect-class rule
  gives the finding's own category.

Without this parity a class discovered here and resolved by a revision would be
lost in the merge or invisible to the panel that ranks the revision.
