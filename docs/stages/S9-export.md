# S9 Manifest and apply

**Purpose.** Turn decisions into one manifest per source and run that the separate apply script acts on; the pipeline never moves, copies or deletes an original (R-002, R-029).

**Input and output.** `decisions` plus the export profile (`export.*`), then `data_root/exports/<run_id>/<source_id>/manifest.parquet` (or `.arrow`), `exports/latest.json` and a report. Manifest columns: [contracts](../../contracts/README.md#manifest).

**Remove.** Computed only here, from the outcome: `export.remove.outcomes` (default `reject`, `duplicate`, `non_image`, `invalid`), `export.remove.no_match` (default `false`, decision 66), `export.remove.unresolved_review` (default `false`, decision 65), and optional `export.remove.flags` that remove even kept items. Changing the export profile rebuilds the manifest from stored decisions without rerunning any stage.

**Tags.** The concept names verbatim, joined by `export.tag_separator`; a name containing the separator is refused with the concept named. Free-style rows, `no_match` and unresolved rows have empty tags.

**Apply script (separate).** Copy or move kept rows into one folder per tag and untagged rows into `export.untagged_folder`; move removed rows to a quarantine root with an undo journal (delete only when configured); parallel, resumable, dry-run by default, never overwrites: [execution](../execution.md#apply-script-separate-decision-66-67). Run only with the user's go.

**Report.** Rows per outcome and reason, rows per tag, rows with several tags, untagged rows, folder health (folder mode), re-crawl list, warnings (`SCORING_FALLBACK`, `PARAM_UNSUPPORTED`, `PROVIDER_REFUSED`, `QUOTA_EXHAUSTED`), the review rate against `decision.review_budget_fraction`, and the statement that no hash-based CSAM screening ran (R-009).

**Failure modes.** A separator inside a concept name (refused); a manifest from an older config (`config_hash` checked by the apply script); tag folder names with characters invalid on the file system (replaced by the apply script).

**Depends on.** S8.
