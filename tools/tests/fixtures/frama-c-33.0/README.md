# Upstream Frama-C 33.0 ACSL grammar spot-check

The `upstream/` subtree contains byte-for-byte copies of 17 selected
`tests/spec` files and their first test oracles from the official
[Frama-C 33.0 (Arsenic) source release](https://www.frama-c.com/download/frama-c-33.0-Arsenic.tar.gz).
The archive SHA-256 is
`9c1cbffd28bb33c17a668107e39c96e4ae7378a3d8249f69b47afc7ee964e9b8`,
also listed by the [opam package](https://opam.ocaml.org/packages/frama-c/frama-c.33.0/).
See `upstream/LICENSE`, `upstream/licenses/`, and
`upstream/ACKNOWLEDGEMENTS.md` for upstream notices and attribution. To check
the copies, run `sha256sum -c upstream.sha256` from this directory.

## Reproduce

From the repository root, including an unpacked GitHub source download:

```sh
make check-upstream-acsl
```

The first run requires Internet access and standard Linux build tools: GNU Make,
Bash, CMake, Ninja (the default generator), a C/C++ compiler, Python 3.11+,
curl, tar, and sha256sum. No checkout/submodule or installed Frama-C is required
for this grammar check. The target downloads the precise llama.cpp source
snapshot rather than depending on the user's local submodule state. The
archive is checked before extraction. The downloaded archive, build sources,
and binary live under the ignored `tools/_build/upstream-acsl/`; the JSON report
is written to `tools/reports/frama-c-upstream/results.json` by default. Reruns
use the cached verifier. To parallelize a cold build, set
`CMAKE_BUILD_PARALLEL_LEVEL=4` (build default: 2).

Recorded November 25, 2026 against SoftEngProj
`cd0fc653f18ab92ac12a5852adbde7ea5df9b412`, with the repository's llama.cpp pin
`b1b770d90d94cad9e9ea5b993bdbc383a522fb28` and the unmodified
`tools/gbnf/acsl.gbnf` (SHA-256
`07680069b7d1977f218c724f9b3f83c10151b9ebd15980921b7aca76115e83d8`).
The llama.cpp archive SHA-256 is
`ae8556670b17c25931cd39eb7c95617650eaf6091bbcff206750583ddde1acb4`.
The checker reads the verifier's printed verdict, not its exit status alone.
`make check-upstream-acsl` writes the report and exits nonzero for
unexpected outcomes or tool errors.

`cases.json` lists the exact upstream paths and source line numbers.
The positive set was selected to exercise simple and behavioral contracts,
allocation and frame clauses, floating-point expressions, validity predicates,
termination, and contracts on declarations as well as definitions. The audit
extracts only the original annotation bytes from the opening delimiter through
the closing delimiter. It does not normalize decoration or whitespace, repair
contracts, preprocess C, or include surrounding code in verifier input. The
selected line-comment control was also passed unchanged. This is a curated
spot-check, not a survey of all Frama-C tests. Sixty-five other annotations in
the selected files were not passed to the verifier (including global and inline
annotations and other cases in the mixed files).

## Observed results

| Case group | Accepted by GBNF | Rejected by GBNF |
|---|---:|---:|
| Function contract blocks from 15 Frama-C parse/typecheck-clean upstream files | 25 | 0 |
| Contract blocks the upstream oracles diagnose in context | 4 | 0 |
| Valid line-comment function contract (delimiter control) | 0 | 1 |
| Inline statement contract (scope control) | 1 | 0 |

Separately from the Make target, the complete 15 positive files passed Frama-C 33.0 with
`-no-autoload-plugins -machdep x86_64 -kernel-warn-key annot-error=abort`
and no WP/proof request. These checks do not state that the contracts are
satisfiable, that they match the implementations, or that every annotation was
retained after any legitimate declaration/definition merge.

The GBNF grammar accepts constructs based on syntax; it cannot resolve
references to undefined or duplicate behavior names
(`behavior_names.c:1,13,31`) or detect the unbound logic variable in
`assignable_location.i:50`. All four diagnostics were reproduced with the
same Frama-C bundle using `-kernel-warn-key annot-error=warning -print`.
The grammar's broader annotation rule also accepts an
inline `returns` specification (`abrupt.i:43`), which is not counted as a
function contract. In contrast, the valid `//@` form in `regions.c:22` is
outside the required `/*@...*/` envelope. These controls do not count against
the 25 positive block cases. No inference or historical experiment rerun was
performed.
