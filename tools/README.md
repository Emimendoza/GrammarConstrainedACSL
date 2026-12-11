# ACSL contract study — dataset preparation

Python 3.11+ tooling for a study of quantization and grammar-constrained ACSL
function-contract generation. This implementation downloads and audits CASP,
extracts a conservative subset, prepares model inputs, and evaluates reference
contracts with Frama-C. Dataset review must precede inference; no models are
downloaded or run.

## Install and test

Run from the repository root:

```sh
make install
make test
```

The core package uses the standard library. The `data` extra installs pinned
PyArrow for Parquet ingestion; `test` installs pinned pytest. Fixture tests run
offline and need neither GPUs nor Frama-C nor a compiled grammar verifier.
One additional integration test runs automatically when `bin/gbnf-validator`
exists, otherwise it skips.

## Reproduce the CASP audit

The default dataset revision is the immutable Hugging Face commit
`336c919c7aa081cc8946ac2378f295e6a984dfb5`. It contains one train Parquet shard
with 506 rows. Fetching uses public HTTPS and requires no token.

```sh
make dataset-fetch
make dataset-sanitize
make dataset-summary
make dataset-sample SAMPLE_SIZE=20 SEED=0
```

Use `make dataset-sanitize WITH_GRAMMAR=0` to clean without building llama.cpp.
The default `make` target still builds `bin/gbnf-validator`.
`make help` lists the workflows. Python commands run inside the managed virtual
environment without requiring shell activation; installation is updated when
`pyproject.toml` changes. The Makefile uses portable stamp targets for generated
output sets and does not require grouped-target support.

Sanitizer source changes, grammar changes and missing generated artifacts cause
`make dataset-sanitize` to rebuild processed data and audit reports. Repeated
up-to-date builds do nothing. `make dataset-refresh` forces that rebuild, also
useful after switching `WITH_GRAMMAR`. These targets replace generated processed
data and reports; they do not overwrite raw source snapshots. Keep separate
research runs with `DATA_DIR=... REPORTS_DIR=...`.

The verifier is invoked as
`bin/gbnf-validator gbnf/acsl.gbnf <contract-file>`.
Its exit status alone **does not indicate validity**: this upstream version
returns 0 for both accepted and rejected inputs. The adapter reads its explicit
verdict; nonzero status or unknown output is `tool_error`.

The authoritative grammar has `root ::= "/*@" body "*/"`. Input must be the
complete block, with no whitespace before or after it. Do not supply only a
continuation after `/*@`. The grammar and upstream repositories are unmodified.

Offline fixture run:

```sh
make dataset-fixture
```

The fixture target writes rerunnable outputs under `work/fixture` (override with
`FIXTURE_DIR=...`) and does not fetch CASP or build the verifier.
The underlying CLI remains available at `.venv/bin/acsl-study` for custom input
and options; its subcommands expose `--help`. Fetch accepts local JSONL/Parquet
files or a directory containing `records.jsonl` through `--input`.
Sanitize supports `--limit N` for an exploratory prefix; the summary explicitly
reports unprocessed rows. Existing output directories cause an error by default.
Use a new run directory for research runs. `--overwrite` explicitly replaces
named artifacts, retaining unrelated files. `--strict` writes the complete audit
and returns 1 if any processed row was excluded, including duplicates. Ordinary
success returns 0; input/schema/output/operational errors return 2. GBNF rejection
does not cause dataset exclusion or strict failure.

## Five-column dataset and Frama-C checks

```sh
make dataset-export
make dataset-validate
# Or run the complete export-and-check workflow:
make dataset-good
```

`dataset-export` writes `data/good/dataset.csv` and `dataset.jsonl` from all
accepted examples. Each row contains exactly one target function and these six
columns, in this CSV order:

1. `Original`: the original target contract and annotated target definition,
   copied verbatim from the verified source. This is a target excerpt, not the
   entire translation unit; full originals remain in `data/processed`.
2. `Extracted Includes (if any)`: actual include directives extracted from the
   original translation unit, in source order. Comment/string lookalikes are
   ignored and comments attached to directives are removed. No headers, macros
   or declarations are invented.
3. `Extracted Function Contract`: the original target block contract.
4. `Extracted function Impl`: the target implementation without ACSL annotations
   or blank lines.
5. `Extracted Function Impl with in-line annotations (but no function contract)`:
   the same target with its original inline annotations retained. Blank lines
   are removed; the enclosing function contract is excluded.

Provenance is a separate `provenance.jsonl` sidecar so the dataset has exactly
six columns. It maps every row to its stable example ID, original dataset row,
filename and function name, with a checksum of all six values.

`dataset-validate` invokes **Frama-C 33.0 (Arsenic)** once per exported row, plus an annotated check when the flag is true on
these exact layouts:

```text
Extracted Includes
Extracted Function Contract
Extracted function Impl
```

```text
Extracted Includes
Extracted Function Contract
Extracted Function Impl with in-line annotations
```

The command sets `-no-autoload-plugins -machdep x86_64 -kernel-warn-key *=abort`.
All kernel warnings are fatal, including invalid annotations, undeclared
function calls, obsolete ACSL, missing returns, and automatic contract merges.
Thus a row that requires missing globals, typedefs, macros, helper functions or
ACSL definitions fails this standalone reconstruction; it is not repaired or
silently given the rest of its source file. A strict warning rejection does not
necessarily imply that the original program is invalid.

**These are parsing/typechecking checks, not formal proofs.** WP and external
provers are not launched; `proof_status` remains `not_run`. Retaining original
loop invariants in the second variant does not establish that they hold.

The checker writes:

- `reports/frama-c/sources/`: both exact C reconstructions for every candidate.
- `reports/frama-c/results.jsonl`: all per-row, per-variant statuses, command
  arguments, exit codes, source hashes, stdout and stderr. Timeouts and tool
  failures are separate statuses. `failure_reasons` in the summary counts
  failed checks; `excluded_row_reasons` counts affected rows per reason.
- `reports/frama-c/summary.json` and `audit.md`: aggregate and per-function
  results, including failures.
- `data/validated/dataset.csv`, `dataset.jsonl`, `provenance.jsonl` and
  `manifest.json`: **only rows that pass both checks**, retaining the same six
  data columns. Its manifest records tool/version/hash, flags, timeout, input
  hashes, software versions and acceptance policy.

The default Make target downloads the official Linux x86_64 bundle, checks its
pinned SHA-256, and extracts it under `_build/frama-c-bundle`. It runs no system
installer and creates no home-directory links. `make frama-c-install` performs
just that setup. GCC, curl, sha256sum and the archive's extraction tools must be
available. Other platforms can supply their own Frama-C 33.0 executable through
`FRAMAC=/path/to/frama-c`. Adjust concurrency and per-check timeout with
`FRAMAC_JOBS=4 FRAMAC_TIMEOUT=30`.

Make rebuilds exports and validation reports when their inputs change. Use
`make dataset-revalidate` to force checks after changing timeout/concurrency
settings without refetching raw data. Prefer a new `DATA_DIR`/`REPORTS_DIR` for
a new research run. Generated CSV/JSONL and binaries remain gitignored.

At the pinned CASP revision, 402 accepted extraction rows produced 804 checks.
292 rows passed both variants and enter the validated dataset. The remaining
110 rows comprise 106 with missing dependencies/declarations, two with obsolete
ACSL, one with a missing-return warning, and one with a header-contract merge
warning. Both variants have the same pass/fail partition in this run. These
counts describe standalone parsing/typechecking under the strict warning policy.

For future inference, use the includes and the clean implementation as inputs.
The `Original`, contract and implementation-with-inline-annotations columns are
reference/evaluation material and must not be exposed as answer-bearing prompt
context.

## WP evaluation of reference contracts

```sh
make dataset-prove
make dataset-proof-summary
```

This evaluates **all validated rows, checking the annotated variant only when its flag is true** with Frama-C
33.0/WP, its Qed simplifier and the Z3/Alt-Ergo/cvc5 portfolio. The pinned solver is installed in the
local virtual environment by `make proof-install`; ordinary installation and
offline fixture tests do not require it. Optional real proof tests run when
Frama-C and Z3 are installed. No code, preconditions, contracts or invariants are
invented or repaired for evaluation. The validated dataset is not filtered by
proof success.

The exact includes + target contract + target function reconstruction is reused
for each variant. WP selects the target function, enables RTE obligations, uses
the `Typed` memory model and `x86_64` machine model, disables proof caches, and
runs one prover process per Frama-C invocation. A report-local Why3 configuration
and private per-run session prevent home-directory configuration writes.

Default limits are two seconds per prover goal, 30 seconds per function variant,
512 MB per prover and four concurrent Frama-C runs. They can be changed with
`WP_TIMEOUT`, `WP_PROCESS_TIMEOUT`, `WP_MEMLIMIT` and `WP_JOBS`. The full commands,
source and tool hashes, versions, limits and model options are recorded.

Outputs are under `reports/wp/` (override with `WP_REPORT_DIR=...`):

- `results.jsonl`: one result per function variant, with original dataset row,
  function name, source hash, command, all structured WP goals, goal counts,
  annotation/vacuity flags, warnings and the aggregate proof status.
- `summary.json` and `audit.md`: per-variant and paired outcomes, with all
  functions retained in the denominators.
- `runs/<example-id>.<variant>/`: the exact `source.c`, unmodified Frama-C
  `goals.json`, stdout/stderr logs, private session and an atomically saved
  `result.json`. Completed results survive an interrupted evaluation.
- `manifest.json`: reproducibility metadata, input hashes, tool versions and
  hashes, configuration fingerprint and a `complete` flag.

Statuses have deliberately narrow meanings:

| Status | Meaning |
| --- | --- |
| `proved` | Every goal in a nonempty structured WP report passed with a valid verdict, and Frama-C exited successfully. |
| `unproved` | Some goals remain undecided or invalid at the obligation level; no concrete program counterexample is established. |
| `timeout` | A pending goal exhausted a prover limit, or the whole function run exceeded its wall-clock limit. Partial goal coverage is not treated as success. |
| `tool_error` | Frama-C/prover execution failed, or its goal report was missing, malformed or unsupported. |
| `no_goals` | WP produced no structured goals; this is not counted as a proof success. |

The runner reads `-wp-report-json`, not the console's `Proved goals` line or the
process exit status alone. Console totals also include automatically handled
termination/unreachable properties that do not appear in that JSON report; our
goal denominators refer specifically to the preserved structured report.

**Proof is conditional on the original preconditions, library specifications
and selected model.** Preconditions are not checked for satisfiability. Obvious
`requires \false`/`ensures \true` forms and admitted annotations are flagged,
but these flags are not a semantic vacuity analysis. An unproved obligation or
a timeout does not demonstrate a contract violation. Counterexample generation
and confirmation are not run. Missing frame conditions and other WP warnings
are retained for inspection. Loop invariants and variants in the annotated
version generate their own proof obligations; removing them changes what can
be established and may change the obligation count. Termination is not claimed
beyond the obligations WP actually generates and checks.

The strict kernel warning policy also applies during WP. A missing library
exit/termination specification can therefore stop a run that passed the earlier
parser checks; such a run is a `tool_error`, not evidence of a contract violation.

RTE is enabled, but Frama-C 33 explicitly skips guards for unaligned pointers
and invalid function-pointer calls. These warnings are recorded; successful
WP evaluation must not be presented as an unrestricted proof of C runtime
safety or as equivalence to some stronger intended specification.

Use `make dataset-reprove` to rerun with changed budgets. Preserve a separate
run with, for example, `make dataset-prove WP_REPORT_DIR=reports/wp-long
WP_TIMEOUT=5 WP_PROCESS_TIMEOUT=60`. `make dataset-proof-resume` resumes a
matching interrupted run without rebuilding its validated inputs. Resume is
rejected if data, implementation, tool hashes or options have changed. The
underlying CLI also supports a positive `--limit` for a pilot prefix in a
separate report directory.

Historical Z3-only evaluation before the skip optimization (292 rows, 584 runs), under the default
two-second goal and 30-second function limits:

| Function-run outcome | Without inline annotations | With original inline annotations |
| --- | ---: | ---: |
| All reported goals proved | 149 | 248 |
| Timeout | 136 | 39 |
| Unproved | 3 | 2 |
| Tool error | 2 | 2 |
| No reported goals | 2 | 1 |
| Total | 292 | 292 |

149 rows proved in both variants; 99 proved only with the original inline
annotations; none proved only without them; 44 proved in neither variant.
For the `sum` example (source row 299), the clean variant proved 1/5 reported
goals and timed out; the annotated variant proved 11/11. These are bounded,
conditional proof outcomes for the reference contracts, not inferred program
counterexamples or evidence about quantization effects.

## Artifacts and provenance

Raw outputs are ignored by git:

- `data/raw/source.parquet` (or local source copy), `records.jsonl`, and
  `manifest.json`: immutable source bytes, original row strings, dataset revision,
  checksums, package versions, and sanitizer revision/source hash.
- `data/processed/examples.jsonl`: accepted examples with separate reference,
  model input, empty prompt context, and evaluation-only verification context.
- `data/processed/excluded.jsonl`: machine-readable reason and original row
  provenance for every exclusion, including duplicates.
- `data/processed/audit.jsonl`: exactly one decision for every processed row.
- `data/processed/raw_records.jsonl`: all original rows, including unprocessed
  rows of limited runs. `raw_row_pointer` uses a zero-based row index.
- `data/processed/manifest.json` and `summary.json`: reproducibility metadata,
  input hash, source hash (including uncommitted code), normalization policy,
  grammar/binary hashes when available, denominators, counts, warnings.
- `reports/sanitization/inventory.json`: pre-transformation schema, types,
  nulls, lengths, repeated files/rows, annotation forms and field locations,
  include locations, and lexical failures.
- `reports/sanitization/audit.md`, `summary.json`, `sample.md`, `sample.jsonl`,
  and `grammar_failures.jsonl`: count tables, 20 deterministic examples for
  manual inspection, and references rejected by the grammar.

JSON uses sorted keys and deterministic order. There are no run timestamps in
data artifacts. Identical inputs and options with the same software produce
byte-identical JSONL and summaries. Raw source strings and their line endings
are preserved. In cleaned implementations, ACSL comments become token
separators, all empty or whitespace-only lines are removed (including blank
lines within ordinary comments), and whitespace left at annotation tails is
trimmed. Nonblank code/comment text, indentation, literals and remaining line
endings are preserved. Original sources
retain auxiliary annotations for later evaluation; recorded offsets refer to
those original sources, not the compact cleaned implementations.

`example_id` hashes the C token sequence and exact reference contract;
`function_group_id` hashes only the C token sequence. Use **function groups**,
and consider source-file groups, when creating future splits: distinct contracts
can describe the same function. Exact contract text is retained in deduplication
to avoid altering literal semantics. Whitespace variants of references may
therefore survive as separate examples within one function group.

## Extraction policy and limits

The scanner distinguishes comments, ACSL comments, strings, character literals,
and escapes. It rejects unterminated constructs, line splicing and trigraphs.
Target identification requires exactly one ordinary function definition in
`function_implementation`, one matching name in the verified translation unit,
and equal C tokens including literals and multi-character operators. The
reference must be a single immediately preceding block function contract.
Contracts attached only to prototypes cannot migrate to later definitions.

Ambiguous targets/contracts, mismatched implementations, unsupported declarators,
aggregate definitions and conditional preprocessing are quarantined. This is a
safe-subset extractor, **not a general C parser**; it does not resolve macros or
dependencies semantically. It may reject a target because another construct in
the same file is unsupported. New extraction rules need fixtures and review.

Annotations are inventoried across all dataset string fields and lexed in the
five source/annotation fields before extraction. The full verified C file is the
reference authority. `acsl_snippet` and `dependency_acls` are untrusted hints;
differences and includes are recorded as warnings. They are never copied into a
prompt. The three required string/null columns are `file_name`,
`verified_c_file_content`, and `function_implementation`; missing columns and
wrong source field types fail with schema errors, and null/empty source rows are
excluded. Other fields are inventoried, preserving schema changes visibly.

Helper declarations, predicates, logic definitions and other functions remain
in evaluation-only `verification_context`. **All prompt context is withheld** in
this first implementation, so references cannot leak through helper contracts.
Source comments/literals that retain obvious ACSL contract text are quarantined.
The resulting function alone may lack includes, typedefs, macros or helper logic
needed by a future inference prompt; selecting safe context remains future work.
Do not feed entire example records to a model: only `model_input_code` and
`prompt_context` are eligible inputs.

For reconstruction, use `evaluation_original_source` with the character offsets
in `target_source_offsets`. `verification_context` is a convenience view with
the target contract and definition removed; concatenating it with the target
does not guarantee original declaration order. Preserve other functions and
auxiliary annotations when evaluating with original context. Record separately
any evaluation that strips loop invariants. Neither version's proof feasibility
is established here.

## Initial measured run

At the pinned dataset revision, the current extractor processed all 506 rows:

| Outcome | Rows |
| --- | ---: |
| Accepted examples | 402 |
| Excluded (including duplicate) | 104 |
| Unique accepted C token sequences | 380 |
| Unique accepted filenames | 351 |
| Accepted functions with auxiliary annotations stripped | 192 |
| Reference GBNF accepted / rejected | 396 / 6 |

| Exclusion reason | Rows |
| --- | ---: |
| unsupported_c_syntax | 79 |
| implementation_mismatch | 12 |
| ambiguous_target | 5 |
| missing_contract | 4 |
| duplicate | 1 |
| multiple_target_functions | 1 |
| unsafe_annotation_removal | 1 |
| unsupported_contract | 1 |

212 accepted rows have a differing ACSL hint; 128 have includes in hints (these
warning counts overlap). The six grammar rejections remain accepted extraction
results and are available in `grammar_failures.jsonl`; the grammar is not edited
to accommodate them. Dataset `verified` values are retained as provenance only.
At the extraction stage, every cleaned reference has Frama-C parse/typecheck
and proof status `not_run`; the later validation and WP stages write their
results separately. Grammar acceptance establishes only membership in the
supplied syntax profile, not ACSL typing, correctness or proof success.

Review the 20-example `sample.md`, exclusions and grammar failures before
accepting/freezing a dataset. Follow-up work can improve dependency selection or
extend correctness scoring. Model inference, quantization and Slurm experiment
execution remain deferred until dataset approval.

CASP: <https://huggingface.co/datasets/nicher92/CASP_dataset>;
paper: <https://arxiv.org/abs/2508.18798>.


## Updated annotation flag and prover portfolio

`has_inline_annotations` controls whether the annotated variant is executed.
When false, its validation/proof record is explicitly `skipped`, with
`executed=false` and no executed command. Only the clean version is required
for dataset acceptance. The flag is checked against actual ACSL comment spans,
not substring matches. Two logical variant records are retained for each row;
`checks`/`runs` count actual executions, while `variant_records` includes skips.
Paired proof comparisons include only rows with inline annotations.

`make proof-install` now also installs checksum-pinned Alt-Ergo 2.6.5 and cvc5
1.2.1 under `_build/provers`. The Alt-Ergo release binary reports its build ID
rather than a numeric version; the exact version output and executable checksum
are recorded. Frama-C must detect every requested solver before evaluation.
`make dataset-prove` uses Z3, Alt-Ergo and cvc5 together with
`-wp-run-all-provers`; non-Qed goals are attempted by all three, and a goal can
be discharged by any solver. This is a portfolio result, not three independent
experiments. Frama-C’s goal JSON contains consolidated/winning-prover statistics, not a full per-prover comparison; verbose logs, commands and prover detection are also retained; the JSON is not an exhaustive per-prover attempt matrix. Existing limits
apply per solver goal and to the entire function run, so wall-clock cutoffs can
leave some solver attempts incomplete. Use `ALT_ERGO` and `CVC5` to override
paths. Older Z3-only results above are historical and not directly comparable
to the new portfolio run. Run `make dataset-reprove` for new limits or a new
`WP_REPORT_DIR` to preserve a separate experiment.


Processed examples normalize CRLF (`\r\n`) to LF (`\n`) before extraction.
All extracted views, including `evaluation_original_source`, use LF, and target
offsets refer to that normalized source. `original_record_sha256` still hashes
the untouched input record. Raw input and `raw_records.jsonl` retain their
original line endings for provenance. Later exports inherit the normalized text.

## Import from another Python project

Install the lightweight package into that project's environment (Python 3.11+):

```sh
python -m pip install 'acsl-study @ git+https://github.com/Emimendoza/SoftEngProj.git@codex-work'
```

No optional extras or submodule initialization are required for importing data.
The package includes the reviewed, frozen 292-row validated checkpoint from
`blobs/dataset.tar.xz`; loading it requires no network access or external tools.

```python
from acsl_study import load_validated_dataset

examples = load_validated_dataset()
for example in examples:
    print(example.example_id, example.has_inline_annotations)
    code = example.implementation
    headers = example.includes
    reference = example.contract
    annotated = example.implementation_with_annotations
    original = example.original
```

Each returned `ValidatedExample` also has `file_name` and `source_row_index`.
The annotation flag is a real Python `bool`. These records describe the
parse/typecheck-validated checkpoint, not a guarantee that every contract is
proved. Keep `original`, `contract` and `implementation_with_annotations` out of
model inputs when they would leak reference information.

To load a different saved checkpoint, pass a validated directory containing
`dataset.jsonl` and `provenance.jsonl`, the original `dataset.tar.xz` archive, or
an archive produced by `make dataset-package`. The loader checks row checksums,
schema, annotation flags and provenance alignment; archives are read without
extracting files. `make dataset-package` only repackages the committed blob into
`src/acsl_study/resources/validated.tar.xz`; it never runs cleaning, validation
or proofs. A checksum receipt in that portable archive identifies its source
blob. Bundled data changes only when the source blob is deliberately updated
and the package archive is rebuilt. Pin the installation to a commit for a
fixed package version in an experiment.

## Run solvers on a Python string

```python
from acsl_study import run_solvers

source = r"""
/*@ assigns \nothing;
    ensures \result == x;
*/
int identity(int x) { return x; }
"""
result = run_solvers(source)
print(result["proof_status"])
print(result["proved_goals"], result["reported_goals"])
print(result["goals"])
print(result["stdout"], result["stderr"])
```

Provide complete C/ACSL text, including any required headers and declarations.
The function checks that exact source once, retaining any inline annotations.
By default it uses Qed plus Z3, Alt-Ergo and cvc5, with the same WP model, strict
kernel warning policy and RTE settings as dataset evaluation. The executables
must already be installed and discoverable on PATH; the function does not
install tools, download anything or run the dataset pipeline.

Pass `frama_c=...`, `z3=...`, `alt_ergo=...`, and `cvc5=...` to supply executable
paths, or set optional solver arguments to `None` to omit them (at least one is
required). This interface requires Frama-C 33.0 and verifies that Frama-C can
detect every requested solver. `make frama-c-install proof-install` sets up the
repository-local tools, which callers can reference using absolute paths.
For example, `frama_c="/path/to/SoftEngProj/_build/frama-c-bundle/bin/frama-c"`
and `z3="/path/to/SoftEngProj/.venv/bin/z3"`; the other two executables are under
`/path/to/SoftEngProj/_build/provers/bin/`.

Parameters include `timeout=2` seconds per prover goal,
`process_timeout=30` seconds for the function invocation, `memlimit=512` MB,
optional `function_name="identity"` to select a function, and `include_dirs=[...]`
for local headers. Without `function_name`, WP considers all functions in the
provided source. CRLF is normalized to LF. Temporary files and private Why3
sessions are removed before returning, even on failure.

Results are JSON-compatible dictionaries containing aggregate status, counts,
raw goal reports, stdout/stderr, return code, tool versions, selected provers,
source checksum and command. Command paths point to removed temporary files;
all goal data and diagnostics needed to inspect the result are returned in
memory. Missing tools, invalid input or unavailable prover integrations raise
`ValueError`. Invalid C/ACSL, proof failures and process timeouts instead return
structured outcomes. `proved` means all nonempty reported WP obligations were
discharged under the original preconditions and selected model; unproved or
timeout does not demonstrate a program counterexample. As with dataset WP,
this is not precondition-satisfiability analysis or unrestricted C runtime safety.
Frama-C's goal reports contain consolidated prover results rather than a full
per-prover attempt matrix.

`make solver-test` checks this API using small synthetic functions, skipping
real-tool tests when the external tools are unavailable. It does not evaluate
the dataset.

## Install tool commands into the repository bin directory

```sh
make tools-install
export PATH="$PWD/bin:$PATH"
```

This exposes `bin/frama-c`, `bin/z3`, `bin/alt-ergo` and `bin/cvc5`. The target
installs the pinned dependencies through the existing installers and links
executable entry points into `bin/`, alongside the grammar validator. Complete
runtimes stay in `_build` and `.venv`, so retain those directories. It creates
no solver links in the venv, requires no system installation, and runs no
proofs or dataset stages. Repeating the target is safe. After adding `bin/` to
PATH, `run_solvers(source)` can find all four tools without explicit paths.
