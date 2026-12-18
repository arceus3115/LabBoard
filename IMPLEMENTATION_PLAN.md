# LabBoard implementation plan

**Build a board that works on the next file.** A scientist [drops a CSV into the browser](ideas.txt#L1-L14), confirms the variables and selects plots and metrics for a group. When they [repeat the analysis](pre-plan.txt#L18-L19), Home and the group tab must show the new values under the correct labels.

[ideas.txt](ideas.txt) and [pre-plan.txt](pre-plan.txt) define scope. The milestones, technical choices and tests below are proposals. External sources document implementation constraints. Browser compatibility and scientific results still need validation.

**Pilot choice.** Start with university plate-reader exports because they exercise both [matrix parsing](pre-plan.txt#L54-L55) and [heatmaps](pre-plan.txt#L47). Confirm access to representative files before committing. Keep [team sharing and facility reports](pre-plan.txt#L41-L42) outside this local pilot.

## M0 · Verify browser feasibility

Use [React and TypeScript](pre-plan.txt#L54) for the interface. Run Pandas, NumPy and SciPy in a Pyodide worker. Use DuckDB-Wasm for column profiles and Plotly for [local interactive charts](pre-plan.txt#L29-L32). Record package versions, browser, device, file size, cold start, repeat load time and peak memory.

| Check | Evidence required before relying on it |
| --- | --- |
| Local processing | After loading dependencies, render a CSV with the network blocked. In a connected run, check that success, failure and export send no filenames, headers, values or results. Repeat at each milestone. |
| Runtime handoff | Transfer a normalized table using [DuckDB-Wasm's Arrow interface](https://duckdb.org/docs/2.0/clients/wasm/data_ingestion). Match Arrow major versions and verify row, missing-value and distinct-value counts. |
| Native parser | Test the full dependency set against [Pyodide's package requirements](https://pyodide.org/en/stable/usage/loading-packages.html). The [allotropy examples](https://pypi.org/project/allotropy/) pass a vendor explicitly. Test automatic detection separately on a known file and a near match. Compare browser output with desktop Python. |
| Export | Compare one transformation in browser and desktop Python. [Plotly.js](https://plotly.com/javascript/static-image-export/) lists SVG and PNG but omits PDF. Test local SVG-to-PDF conversion separately. |

Proceed to M1 once the local CSV path works. An unresolved native parser or PDF check stays open for M2 or M5 respectively.

## M1 · Prove the repeat workflow

Build the [mapping preview](pre-plan.txt#L25-L27), grouped bar with individual points, strip plot, [Home and group tabs](ideas.txt#L11-L14), and [one-click recipe save](pre-plan.txt#L49). Keep one active dataset in memory. Persist only the recipe locally.

**Acceptance test.** Use three synthetic files. Each condition has replicate IDs 1, 2 and 3. Treat these as identifiers. Verify sample SD when M4 ships.

| Input | Signal values by condition | Expected result |
| --- | --- | --- |
| First CSV with columns `Condition`, `Replicate`, `Signal (AU)` | A has 2, 4, 6 and B has 3, 5, 7 | Six points, means 4 and 5, sample SD 2 for each |
| Repeat CSV with Signal moved to the first column | A has 4, 8, 12 and B has 6, 10, 14 | Six new points, means 8 and 10, sample SD 4 for each |
| Repeat with `Signal (mV)` replacing `Signal (AU)` | Unchanged | Flag the unit conflict. Keep the previous board and saved recipe intact |

1. Preview original headers, units and rows. Automatically suggest Condition as independent and Signal as dependent. Confirm and reach Home within two clicks after the first drop.
2. Create a tab containing only the strip plot and mean by condition. Home retains both plots.
3. Save, reload, select the recipe and drop Repeat. Both tabs must refresh without remapping. A late result from an earlier drop must never overwrite them.
4. Drop the third file. Require review before replacing the board. Never relabel or convert units silently.

## M2 · Expand ingestion

Use the [three ingestion tiers](pre-plan.txt#L23-L27). The recipe tier follows either parser.

1. **Native.** For a unique, verified instrument match, parse to the Allotrope Simple Model with `allotropy`. If parsing fails, offer table review only when a coherent table exists. Otherwise identify the unsupported layout.
2. **Tabular.** Handle CSV, TSV and XLSX. Detect quoted delimiters, metadata blocks, worksheet ranges, multi-row headers, units, raw versus calculated fields, groups and replicates. Ask for confirmation when sheets, labels or roles are ambiguous. Fuzzy matches are suggestions.
3. **Replay.** Match parser, layout, required field names, types and units. Allow reordered columns and unrelated extras. Missing, renamed, duplicated or incompatible fields return to review.

**Pass when** equivalent exports produce identical measurements, roles, units and grouping. Retain source coordinates through reshaping. Test [96- and 384-position matrices](pre-plan.txt#L47) for orientation, duplicate positions and the distinction between zero, empty and invalid cells.

## M3 · Complete dashboards and recipes

Populate Home with [three to five eligible views](pre-plan.txt#L47), fewer when necessary. Rank confirmed layouts first, then views that expose the assigned variables and individual observations. Let users select plots and metrics for each named tab independently of the experimental groups in the file.

| Confirmed data | Views to offer | Check |
| --- | --- | --- |
| Category and numeric response | Grouped bar with points, strip, box, violin | Preserve counts and repeated values. Suppress undefined densities. |
| Plate position and measurement | Heatmap | Verify corners and blanks. |
| Time and measurement | Time series | Sort within each series and keep series separate. |
| Two numeric fields | Scatter | Preserve raw points if regression fails. |

**Recipe contract.** Save the [JSON recipe](pre-plan.txt#L57) with a schema version, parser and layout, field keys and roles, units and types, ordered transforms, chart and metric definitions, overlay settings, and view IDs for Home and each named tab. Exclude input rows and computed results. Reject unknown versions or broken references before replacing the board.

**Pass when** reload and replay preserve group selections and transforms across supported layouts. Recompute every view from the new file.

## M4 · Validate analyses

The [analysis stages](ideas.txt#L4-L9) leave “derivative” undefined. Provisionally assign raw plots to stage 1, summaries, comparisons and linear regression to stage 2, and [dose-response curves and Kaplan–Meier](pre-plan.txt#L56) to stage 3. These complete nine chart families, counting 4PL and 5PL together. Leave numerical differentiation and unnamed models open for research.

| Analysis | Required behavior |
| --- | --- |
| [Error bars](https://pubmed.ncbi.nlm.nih.gov/17420288/) | Label SD, SEM or 95% CI and show the included count. |
| [t-test](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html) and [ANOVA](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.f_oneway.html) | Confirm design, independence, method variant and missing-value rules. Run applicable checks and label p-values. A replicate ID alone cannot establish independence. |
| [Linear regression](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.linregress.html) | Label slope and intercept. Withhold the fit for a constant predictor. |
| 4PL and 5PL dose-response curves | Confirm dose and response roles. Define each model before using [SciPy's nonlinear fitting routine](https://docs.scipy.org/doc/scipy/reference/generated/scipy.optimize.curve_fit.html). Compare reference predictions and flag nonconvergence. |
| [Kaplan–Meier](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ecdf.html) | Confirm duration and event coding. Test ties and right-censoring against a reviewed example. |

**Pass when** each method matches an independently checked example within predefined tolerances and handles an invalid case. Rerun [one-click overlay checks](pre-plan.txt#L48) on replay. If a check fails, retain valid raw plots, remove stale annotations and explain the missing result.

## M5 · Verify reproducibility and figure exports

- **[Export Python Script](pre-plan.txt#L32).** Generate readable Python in one click using the same parser, transforms, calculations and chart definitions. Include package versions and a local file argument. Run it in a clean environment on each original input format. Compare rows, exclusions, units, series and statistics with the browser.
- **[SVG and PDF](pre-plan.txt#L40) plus [300-DPI PNG](pre-plan.txt#L56).** Open each export independently. Check labels, clipping, annotations and expected vector elements. A 6 × 4 inch PNG must contain 1800 × 1200 pixels at the intended print size.

## M6 · Pilot and release decision

Observe [15 bench scientists in one domain](pre-plan.txt#L58) using two permitted exports each. Establish expected fields, units, counts and a known result before each session. Observe first drop, group creation, recipe replay and export. Keep files on participants' devices.

Report unaided, assisted, failed and unattempted tasks out of 15. Record mapping clicks, timings by file size, correctness and recurring parser failures. Rank parser fixes by affected participants and failed repeat runs.

**Block release** for transmission of user data over the network, silent mapping errors, stale results or unexplained differences from reference values or exported Python. Reproduce each failure with a synthetic example and rerun the affected checks before release.
