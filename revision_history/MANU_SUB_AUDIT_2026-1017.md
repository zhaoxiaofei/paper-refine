# Manuscript-submission audit — 2026-10-17

Scope: the two delivered packages
`manuscript-postgrad-data/cnb-to34-1017-0148-47df4d7/` and
`manuscript-postgrad-data/neohet-to16-1017-0148-47df4d7/`; the Grok candidate
list in `audit_data/2026-1017-0900-manu-sub-audit/grok-build.txt`; and the
operator's three rules for this round (hand-off markers, evidence-area
references, placeholder files). Every candidate below was re-checked against
the package itself; the commands that reproduce each row are in §4.

Tiers and severities use the one ranking vocabulary (AGENTS.md rule 6):
correctness > preservation > completeness > consistency > writing > formatting,
and Fatal / Critical / Major / Minor.

## 1. CopyNumBench (`cnb-to34`, Nature Biotechnology)

| id | finding | tier / severity | status | evidence |
|---|---|---|---|---|
| C-1 | The SUBMITTED main text still carries the pipeline marker `[AUTHOR TO COMPLETE: versions of bedtools, Seurat, cellsnp-lite and UCSC liftOver]` | completeness / Major | **confirmed** | `cnb-34-2-mainText-773d9a6.docx`, Software paragraph (document.xml para 102); 1 marker in the file |
| C-2 | The deposited MCB statistics tables define one verdict two ways: 26 rows have a p-value and a 95% MCB interval that disagree under the caption's own rule (11 rows in the scWGS table, 15 in the scRNA table). Worst: AneuFinder, Hap_1, `nonintCN_PCC` — p = 0.115 with CI [−0.51, −0.02] ("entirely below 0 = significantly inferior") | consistency / Major | **confirmed** | `raw_data/bench-results-26-07-15-updated.plots.stats.mcb.tex:41`; the same class at line 55 (SCYN) and, in `raw_data/mcb.tex`, SCEVAN 2023 and inferCNA 2019 |
| C-3 | The Results paragraph calls the six listed metric IDs "the row labels of Fig. 2", but Fig. 2 draws **eight** row labels (it also draws `breakpoint_precision` and `breakpoint_recall`) and 15 scenario-by-metric blocks. The "14 of the 15 blocks" count is right; the metric list cannot produce it | consistency / Minor | **confirmed** | `raw_data/source_data/Fig2_scWGS_caller_grid.tsv`: 15 distinct (scenario, metric) pairs; `Fig2_caller_mcb.tsv`: 16 blocks (8 metrics × 2 scenarios); Fig. 2 image row labels |
| C-4 | The Discussion says CHISEL "did not perform well even when we supplied phased single-nucleotide polymorphisms (SNPs) as ground-truth haplotypes", while the Methods' Step 1 partitions germline variants **at random** into two haplotypes and true phasing is supplied only for HG008 | correctness / Major | **confirmed** | main text Discussion para 58 vs Methods Step 1 (para 80) and the HG008 Methods (para 94) |
| C-5 | Grok: "Figure 3d still plots the CHISEL runs the text says were removed" | — | **rejected as stated; corrected** | The ACT panel draws CHISEL as hatched "Not applicable" in every row (pixel-verified on `raw_data/Fig3_ploidy_balloons.pdf`; the docx embeds `raw_data/Fig3_ploidy_balloons.png` byte-identically). What IS true: the **deposited source table** keeps 15 CHISEL ACT rows with `failed = False` (BT20 92.69%, TN2 94.14%, TN4 27.85%) — a stale table that contradicts the figure, the Methods, and the MANIFEST's "the source data and the figures can never drift apart" |
| C-6 | The published copy keeps the Zotero bibliography as a live field (`ADDIN ZOTERO_BIBL … CSL_BIBLIOGRAPHY`) and 126 live citation fields | formatting / Minor | **confirmed, by design** | the pipeline's recorded policy leaves fields live and says so in `final_clean_version.readme.md`; flattening is an author step (`decide --unlink-zotero-fields`) |
| C-7 | The deposited **pooled** MCB table (Fig. 3 statistics) is computed on the 9 germline donors only, while its caption says "The first section pools every donor of the four panels (primary)" and the manuscript's own Supplementary Table S3 pools 21 units (9 donors + 12 ACT samples). Means differ materially: AneuFinder 69.37 vs 80.94, FLCNA 54.45 vs 34.58, SCCNV 52.11 vs 27.76, Ginkgo-uncapped 98.88 vs 87.17; the Hsu ranking follows its own subset | consistency / Major | **confirmed** | `raw_data/source_data/Fig3_ploidy_mcb_pooled.tsv` (`n_units = 9` on all 20 rows) vs `Fig3_ploidy_pooled_units.tsv` (21 rows for 16 method|cap groups); caption of `raw_data/bench-results-26-07-15-updated.ploidy-plots.pooled.stats.mcb.tex`; S3 in the supplementary PDF (n = 21). A complete-block restriction is a legitimate reason for n = 9, but then the caption and the mean column must say so and name the units — as deposited, two surfaces of one analysis describe different populations |
| C-8 | The required Reporting Summary's software list omits five tools the manuscript's Software paragraph names: bedtools, Seurat, cellsnp-lite, Eagle and UCSC liftOver (the four the main text still marks as missing versions, plus Eagle) | completeness / Minor | **confirmed** | summary PDF's "Software and code" section vs the main text's Software paragraph (both re-extracted; the summary names ~30 tools, none of these) |

Notes that are **not** defects: the read-length labels (TN6/TN7 at 36/152 bp),
the donor merge (9 germline donors + 12 ACT samples, n = 21), the 16% / 7% /
37% simulator wraparound numbers, and the pairwise test's n = 9 all match the
shipped tables. Supplementary Table S2 matches its deposited source table
row-for-row (64 rows, 0 value mismatches).

The delivered package was audited in both shapes that exist on disk: the
pipeline's own `final_clean_version_*.zip` (2026-10-17 03:53) and the
re-saved directory copy (08:20). Their main texts embed the **same** Figure 3
image (`word/media/image3.png` = `raw_data/Fig3_ploidy_balloons.png`,
md5 `15143a3045d2a3c1d2e2e131c3094578`), so C-5 applies to both.

Grok's "the reporting summary omits those tools as well": the Reporting
Summary PDF names none of the four tools, but its text carries no software
inventory field at all (0 hits for any of `bedtools`, `Seurat`, `cellsnp-lite`,
`liftOver`), so this is **not** counted as a separate defect — the missing
versions are the one gap already counted in C-1.

## 2. NeoHeteroclitic (`neohet-to16`, submitted to Nature Biotechnology)

| id | finding | tier / severity | status | evidence |
|---|---|---|---|---|
| N-1 | Grok: a seventh study (Zhou et al., p15E/KSPWFTTL) is dropped on a one-letter header and it "breaks the headline" | — | **rejected (corrected in this pass)** | The manuscript itself states the exclusion and its reason: "One further labeled series in the analysis archive, a single-mismatch series for the murine leukemia p15E antigen (Zhou et al., 21), is an earlier-format raw pipeline output of a seventh study. Its MixMHCpred affinity column is spelled MixMHCPred_aff, so it fails the twelve-column inclusion rule and was therefore not assembled into the curated benchmark." Table 3 lists the six studies / 30 datasets the paper uses; b9 is not one of them. The recomputation is right (three PWM outputs 0.444, the two Motif-Atlas outputs 0.694 on that antigen) but it describes a series the paper explicitly excludes, so the headline is not falsified. The *hazard* — a header near-miss silently dropping a table — remains worth a preventive scan (PKG-11) |
| N-2 | The Reporting Summary is the pipeline's scaffold — six `[AUTHOR TO COMPLETE: …]` markers, no filled Nature Portfolio form — and it matches the submission pattern, so it ships | completeness / Major | **confirmed** | `neohetero-17-4-reportingSummary-bbb4e84.docx`: 6 markers; the residual gate itself refuses the decision for them |
| N-3 | The cover letter (1 Oct 2026) says "Related manuscripts: none … not under consideration elsewhere", while the package carries the iScience decision `ISCIENCE-D-26-11070` of 29 Sep 2026 (reject/transfer with reviewer reports). The letter never mentions it | consistency / Major | **confirmed** | `neohetero-17-1-coverLetter-bbb4e84.docx:17`; `human-review-feedback/iScience_feedback_from_reviewers_and_editors.txt` |
| N-4 | The package is still a Frontiers TEMPLATE in its form (`FrontiersTemplate` in the main-text filename; Frontiers section style `Introduction` / `Materials and Methods` / `Results` / `Discussion`; Frontiers author–year reference style, e.g. "Buonaguro L, Tagliamonte M. … Frontiers in Immunology (2023) 14:1210044. doi: …") while it is addressed to Nature Biotechnology, which uses numbered references and a Methods section at the end | consistency / Major | **confirmed, with a correction** | filename + heading styles + reference style. Correction to Grok: the body carries no Frontiers conflict/editor boilerplate (0 hits for "Conflict of interest", "Edited by", "Reviewed by"); the 32 body "Frontiers" strings are all Zotero `container-title` metadata for cited papers |
| N-5 | Figure 3's legend states a −0.50 to 0.50 colour scale, but printed cells reach 0.622 and −0.603 (saturated colours) | formatting / Minor | **confirmed** | `figures/Figure3.png` (D27 `MixMHCpred_motif` 0.622***; D29 `Dist_conserv` −0.603***) |
| N-6 | Grok: "the educated-vs-naive SCC range is attributed to the wrong methods" | — | **rejected** | The Methods define the PWM family as MMP_aff, MMP_motif (MMP_loglike), MMA_motif, MMA_diff and PRIME_imm. On D27 those five cells read 0.527, 0.622, 0.527, 0.527, 0.605 → 0.527–0.622 exactly as the text says; on D28 0.208, 0.248, 0.219, 0.219, 0.168 → 0.168–0.248. `0.622` is MixMHCpred_motif (a PWM method), not MHCflurry; `0.168` is PRIME_imm, not netMHCpan_EL |
| N-7 | Grok: "the mean-row stars are the smallest p, not a test of the mean" | — | **not a defect (disclosed)** | the Figure 3 legend states exactly that ("In the bottom row the value is the mean of the column but the asterisks are the smallest p value in that column") |
| N-8 | The status layer contradicts itself: `certification.certified: false` for the six shipped markers, beside `readiness.submission_ready: true` with **zero** findings | consistency / Major | **confirmed (pipeline defect)** | `reports/decision.json` of the neohet root |
| N-9 | `code/README_RERUN.md` documents `raw_data/hpep-v07.zip` as its input | — | **rejected** | `raw_data/hpep-v07.zip` IS present (10,020,242 bytes); the unpacked `mnt/d/tmp/*.tsv` beside it are its loose copies. (Grok did not claim this; it is listed because this audit checked it.) |
| N-10 | The cover letter says "Independent T cell, immunization and tumor-control outcomes, and TCR clonotype responses, corroborate this result", while the manuscript's own D30 result is null: "no method is significantly positively correlated with heterocliticity: the five PWM metrics lie between −0.091 and 0.021, indistinguishable from chance" | consistency / Minor | **confirmed** | `neohetero-17-1-coverLetter-bbb4e84.docx` para 10 vs main text Discussion paragraph on NLVPMVATV (D30) |

## 3. What the repo now does about these classes

1. **`--with-author-to-complete-in-readme` (default) /
   `--with-author-to-complete` / `--without-author-to-complete`**
   (`set-author-to-complete`, config key `author_to_complete`). The default
   `readme` mode forbids the `[AUTHOR TO COMPLETE: …]` token in every document
   and records each missing item in ONE `README-AUTHOR-TO-COMPLETE.md` in the
   package root, beside the cover letter and main text; the submission copy
   drops it as a `README*.md`, no submitted document may depend on it, and it
   never enters a judge view. The stage prompt asks for the README; a stage
   that instead leaves the item in `MANUAL_STEPS.md` in marker form has it
   moved into the README by the postcheck. `document` keeps the old
   in-document marker convention, and `off` sends the item to
   `MANUAL_STEPS.md`. Every prompt (all four master-prompt excerpts, the
   end-of-prompt reminders, the rewrite prompt's canonical-output block, and
   the judge in its own provenance-free wording) carries the matching rule.
   Outside `document`, a stage attempt that ADDS a marker fails, a shipped
   marker is a gating residual, and readiness reports it as `AUTH-1`
   (blocking under `readme`/`off`; under `document` an advisory hand-off, so
   readiness and certification can no longer contradict each other); `AUTH-2`
   names the hand-off README and its item count as a blocking readiness
   finding. The probe prompt now carries
   the rule too (it carried none).
2. **PKG-10: evidence-area references.** A submitted file may reference a file
   inside `raw_data/` (or a sibling area) only when it is (a) a figure/table
   whose content the submission carries — bytes embedded in a submitted document,
   or a display table the parent `.tex` typesets — or (b) a file a `.tex` file
   in the area's parent directory inputs, directly or through nested
   `\input`/`\include`/`\includegraphics`/`\includepdf`/`\addbibresource`/
   `\bibliography`/`\pgfplotstableread`/`\lstinputlisting`/`\subfile`/`\import`.
   The report (`non_submitted_reference_rows`, rows carry `area_rule: PKG-10`)
   and the mechanical sentence removal share the same exception set.
3. **Placeholder files are ignored.** `--placeholder-file` /
   `set-placeholder-file` / a `Placeholder files:` README line declare them; the
   detector also finds identical bytes under two different sample/dataset names
   (haplotype/variant-style inputs). They are listed in the evidence pack under
   "Placeholder files -- ignored", never usable as a producer; the real partner
   of a declared placeholder stays evidence. The M30 negative-claim seed now
   keeps **every** producer for a method token (up to six) and ranks them by the
   sentence's own context — the CHISEL "not evaluated on ACT" claim now points
   at `Fig3_ploidy_balloons.tsv` (whose `ACT` panel carries the rows) instead of
   only at the germline MCB table where the pairing looked like a false
   positive.
4. **PKG-11** (header near-miss), **PKG-12** (p/CI verdict conflict under the
   table caption's own rule, strong direction first) and **PKG-14** (undisclosed
   prior editorial decision) run on every produced package and published copy;
   their rows are seeded in the evidence pack and block the readiness verdict.
   M30's seed description now also tells the session how to verify an
   "N scenario-by-metric blocks" count and to check the metric IDs against the
   figure's own row labels.
5. **Second pass, same day — two more preventive scans** (from the findings
   above):
   * **PKG-15**: a `*mcb*pooled*.tsv` whose `n_units`/`mean` do not match the
     sibling `*units*.tsv` (per-method unit count and mean), with the table's own
     caption quoted in the row. It reports the 15 method|cap rows of C-7 and
     leaves per-panel tables alone (they legitimately test their own units).
     The row names the complete-block restriction as the legitimate explanation
     when that is what happened — the defect is the unstated population, not the
     test.
   * **PKG-16** (advisory): the required form's software inventory vs the tools
     the manuscript's `Software.` paragraph names. It reports the five omissions
     of C-8 and stays silent when the manuscript has no software paragraph (the
     NeoHeteroclitic main text keeps its software in Table 1, so the check does
     not fire there).
   Both are seeded in the evidence pack under the package self-consistency
   section; PKG-15 blocks readiness, PKG-16 is advisory because its tool
   extraction is a heuristic.

## 4. Reproduce

```bash
# C-2 / N-1 / N-3 / C-3 (read-only scans over the delivered packages)
python3 - <<'PY'
import paper_refine_pipeline as P
from pathlib import Path
cnb = Path(".../cnb-to34-1017-0148-47df4d7/final_clean_version_cnb-to34-1017-0148-47df4d7")
neo = Path(".../neohet-to16-1017-0148-47df4d7/final_clean_version_neohet-to16-1017-0148-47df4d7")
print(len(P.scan_mcb_rule_conflicts(cnb)), [r["line"] for r in P.scan_mcb_rule_conflicts(cnb)])
print(P.scan_column_name_near_misses(neo))
print(P.scan_prior_submission_disclosure(neo))
print([(r["reference"], r["detail"][:80]) for r in P.scan_pooled_table_mismatches(cnb)][:3])
print([r["reference"] for r in P.scan_form_software_coverage(cnb)])
PY

# N-1: the dropped antigen, recomputed from its own table
cd .../final_clean_version_neohet-to16-1017-0148-47df4d7
python3 -c "import csv;r=list(csv.DictReader(open('raw_data/mnt/d/tmp/hpep-v07.b9.p15E.H-2-Kb.KSPWFTTL-position-3.tsv'),delimiter='\t'));print(len(r),'rows; column has MixMHCPred_aff:', 'MixMHCPred_aff' in r[0])"
grep -c KSPWFTTL code/auprc_out/auprc_per_table.csv   # 0

# C-5: the ACT panel, pixel-checked (CHISEL is hatched = not applicable)
pdftoppm -r 300 -png -f 1 -l 1 raw_data/Fig3_ploidy_balloons.pdf /tmp/fig3 && \
  convert /tmp/fig3-1.png -crop 1285x620+1285+1900 +repage /tmp/act.png
md5sum raw_data/Fig3_ploidy_balloons.png   # equals word/media/image3.png in the main text

# the new regression suite (the three rules + the three scans)
python3 .paper_test/test_manu_sub_audit_2026_1017.py
```

## 5. Left to the author (not safely automatable)

* C-2: choose which of the two significance columns decides the MCB table's
  verdict (or drop the equivalence sentence from the caption) and regenerate it.
* C-4: scope the Discussion sentence to HG008 (the only setting with phased
  variants) or say which setting supplied them.
* C-3: correct the "six metrics … row labels of Fig. 2" sentence to the eight
  labels (or to the six metrics including their two breakpoint components).
* C-5: mark the 15 CHISEL ACT rows in `Fig3_ploidy_balloons.tsv` as not
  evaluable (or remove them), so the deposited table stops contradicting the
  figure and the MANIFEST.
* N-1: rename the b9 header (or make the aggregation accept both spellings and
  report skipped inputs), then regenerate the AUPRC outputs, Table S2 and the
  headline sentence.
* N-2/N-4: fill the journal's current Reporting Summary; re-conform the
  manuscript to the Nature Biotechnology template (a `conform` run is the
  pipeline route).
* N-3: disclose the iScience decision in the cover letter (or scope the
  statement so it stays true).
* N-5: extend Figure 3's colour scale to cover the printed cells.
* C-7: state in the pooled MCB table's caption (and in a labelled mean column)
  that its primary section is the complete-block subset of 9 germline donors, or
  recompute it over the 21 pooled units; make S3 and the MCB table agree.
* C-8: add bedtools, Seurat, cellsnp-lite, Eagle and UCSC liftOver to the
  Reporting Summary's software list (with versions), or say in the manuscript
  that they did not contribute to the reported results.
* N-10: scope the cover letter's corroboration sentence so it does not claim
  the D30 (null) TCR-clonotype result as corroboration.

## 6. Third pass — the `Additional_Issues` list (same day)

Every item was re-checked against the package (the source tables, the
supplement and the reference list). Dispositions:

| id | issue | status | evidence |
|---|---|---|---|
| A-1 | CopyNumBench: the purity-floor result contradicts the note it cites | **confirmed, with a nuance** | Main text: "on low-purity primary tumors (Ginkgo-inferred tumor purity < 0.20), all seven callers performed near-randomly … The weaker signal is expected: a sample with 5% tumor cells carries approximately 5% of the tumor CNV signal of a pure tumor sample." The cited Supplementary Note 1 agrees the metrics approach chance ("tended to approach chance levels in several datasets") but says "They should therefore **not be interpreted as demonstrating an intrinsic failure**", and its Limitations call the 85% rule an artifact ("The failure on the BCIS28T and related datasets is therefore **not evidence** that Numbat, CopyKAT, or other callers are inherently unable to handle low-purity samples"). So the note contradicts the *interpretation* (a caller "purity floor"), and the 5%-dilution sentence is bulk reasoning that does not apply to per-cell profiles; the observation itself is not contradicted |
| A-2 | CopyNumBench: the reporting summary denies a threshold the Methods describe | **confirmed** | Summary: "no overlap between the data used for parameter selection and the data used for evaluation" / "thresholds … fixed before …". Methods: "The 85% threshold was selected empirically to match manual karyotyping on the cell-line datasets and was held fixed across all 41 datasets" — and the cell lines (A375, HCT116, MDA-MB-231, …) are among the 41. Separately, SCYN's Gini cutoff was relaxed 0.12 → 0.21 and `mapq20_thresh` set to 0.1 "because the default thresholds retained no cells" (Methods). The "fixed before the final metrics were inspected" half can stay true (selection used karyotyping, not the metrics); the no-overlap claim cannot |
| A-3 | CopyNumBench: ref. 43 does not support its sentence | **confirmed** | "In the future, single-cell telomere-to-telomere co-sequencing with other omics43 …"; ref. 43 = Nurk et al., "The complete sequence of a human genome", Science 376, 44–53 (2022) — the bulk CHM13 assembly, not a single-cell co-sequencing method |
| A-4 | CopyNumBench: "Ginkgo recovered the three karyotype-defined subpopulations" | **confirmed** (the batch sub-claim is not verifiable offline) | The three classes are spliced from two cultures (NIST passage 18: 17/20 at 34–36 + 3/20 WGD at 68–70; MGH passage 31: 2/25 >100, the other spreads not described as a class); the dendrogram is cut at k = 3 for every caller; the Methods admit "We did not compute a cluster-to-karyotype concordance statistic such as an adjusted Rand index". Ginkgo's cut is 7/32/81, HMMcopy's is one cluster of 120 — the proportions match neither 17:3 nor 23:2. The claimed batch (BioSkryb 0823p23) is not in the corpus, so that sub-claim was not independently checked |
| A-5 | CopyNumBench: CopyKAT is not the highest tumor/normal average on the shipped grid | **confirmed against the only shipped numeric surface** | Supplementary Note 1: "CopyKAT gave the highest average ROC-AUC; Numbat, CaSpER, and SCEVAN followed closely" (cites Supplementary Fig. S31). `Fig5_scRNA_swarm_grid.tsv`: plain Numbat **0.759** (12 datasets) vs plain CopyKAT **0.751** (13); `copykat_cellline_autoInferRef` 0.713 and `copykat_autoInferRef` 0.683. The 34-dataset heatmap's numbers are not shipped, so the claim is unverifiable and contradicted on the available surface |
| A-6 | NeoHeteroclitic: the heterocliticity definition contradicts its next clause | **confirmed** | G(y) = Σ N(c,y)/N(c,x); the text says "a clonotype with a small non-zero parental response can contribute disproportionately to G(y)", then "a variant with G(y) > G(x) activates more of the parental repertoire, more strongly, than the parent does". One inflated ratio produces the inequality; it does not show more clonotypes or a stronger response in each |
| A-7 | NeoHeteroclitic: "SD" is two different estimators | **confirmed** | Table S1: "SD is the population standard deviation (denominator n) across the 26 datasets" (MixMHCpred affinity 0.137). Table 4: "SD across antigens is the sample standard deviation (denominator n − 1)". The prose uses "SD" for both without qualification ("SDs across datasets of 0.14 to 0.23"; "SD 0.077 versus 0.184") |
| A-8 | NeoHeteroclitic: Figure 4's information content is not what the caption defines | **confirmed** | Caption: "Information content is the per-position logo height in bits … derived from the log-likelihood of the residue at that position relative to a uniform background." Position information content is the expected log-likelihood ratio, Σ p log₂(p/q) (q = uniform), and a letter's height is its frequency times that quantity; a single residue's log-likelihood is neither |
| A-9 | CopyNumBench: the Reporting Summary says failures "are reported in the deposited result tables rather than being omitted", but they are omitted/unmarked | **confirmed (new in this pass)** | The form: "Cases in which a tool failed to run or returned no calls are reported in the deposited result tables rather than being omitted." `Fig3_ploidy_balloons.tsv` has **no SCYN row in the ACT panel** (the text says "SCYN produced no output on any ACT sample"), and its `failed` column is `False` on all 1,815 rows — including the 15 CHISEL ACT rows the text says were discarded as biased. So the failure is omitted from the table the form points at, and the column that should mark it never does |

Guards added (all seeded in the evidence pack and reach readiness; blocking
unless marked advisory):

* **PKG-17** — a required form's design claim vs the Methods' own selection
  sentence (A-2; blocking).
* **PKG-18** — a prose "X gave the highest average <metric>" recomputed from a
  shipped per-dataset grid (A-5; advisory when the sentence cites a figure whose
  numbers are not shipped, blocking otherwise).
* **PKG-19** — a "recovered the N subpopulations" claim with a fixed k and/or a
  stated absence of a concordance statistic, with the caller's shipped cluster
  sizes quoted (A-4; advisory).
* **PKG-20** — one symbol ("SD") defined with two different denominators while
  the prose uses it unqualified (A-7; advisory).
* **PKG-21** — a paragraph that admits one term can distort a measure and then
  draws a comparative inference from it (A-6; advisory).
* **PKG-22** — a main-text claim citing a supplementary note whose closest
  negated sentence says the result must not be read that way (A-1; advisory;
  requires a shared non-method subject, so unrelated note limitations are not
  paired).
* **PKG-23** — a "single-cell …" claim whose citation resolves to a bulk genome
  assembly (A-3; advisory; narrow by design).
* **PKG-24** — a caption defining information content as a single residue's
  log-likelihood (A-8; advisory).
* **PKG-25** — a form's "failures are reported in the deposited tables, not
  omitted" beside a table that omits the failed tool for the cohort (or carries
  its rows with `failed = False`) while the text says it produced no output /
  was excluded (A-9; the omission row is blocking, the unmarked-rows row is
  medium).

**Checked and rejected** (a candidate raised after the list above):

* **The ACT expected-ploidy source** — "the supplementary tables have no ploidy
  info measured by FACS with DAPI staining" is **not true**. Minussi et al.
  (2021), Supplementary Table 1 ("Clinical Tumor Information and Sequencing
  Metrics", PMC8049101), carries a per-sample `ploidy` column whose legend reads
  "**FACS mean ploidy of the aneuploid cell population**": TN1 3.45, TN2 3.03,
  TN3 3.44, TN4 3.76, TN5 2.65, TN6 3.17, TN7 3.15, TN8 3.95; MDA-MB-231 2.41,
  MDA-MB-157 2.55, BT-20 2.70, MDA-MB-453 4.17. Those are exactly the
  `expected_ploidy_mean` values shipped in
  `raw_data/source_data/Fig3_ploidy_balloons.tsv`. The paper's Methods also
  state the DAPI/FACS derivation ("Average tumor ploidy was calculated with DAPI
  fluorescence values from FACS sorting data … the ratio of the mean DAPI
  fluorescence from the gated aneuploid population over the mean DAPI
  fluorescence of the 2N population was multiplied by 2"). The manuscript's
  sentence is therefore supported by the cited table.
