from collections import Counter
import re
from .c_lexer import scan, UnsafeSource
from .dataset import digest


def inventory(rows):
    fields = sorted(set().union(*(row.keys() for row in rows)))
    result = {"rows": len(rows), "fields": {},
              "repeated_file_names": {k: v for k, v in sorted(Counter(r.get("file_name") for r in rows).items(), key=lambda kv: str(kv[0])) if v > 1},
              "exact_duplicate_rows": len(rows) - len({digest(r) for r in rows})}
    for field in fields:
        values = [r.get(field) for r in rows]
        lengths = [len(v) for v in values if isinstance(v, str)]
        annotation_rows = []
        malformed_rows = []
        forms = Counter()
        includes = []
        for i, value in enumerate(values):
            if not isinstance(value, str):
                continue
            try:
                annotations = [s for s in scan(value) if s.kind == "annotation"]
                if annotations:
                    annotation_rows.append(i)
                for span in annotations:
                    forms.update(re.findall(r"\b(?:requires|ensures|assigns|behavior|predicate|logic|axiomatic|lemma|assert|loop\s+invariant|loop\s+variant)\b", value[span.start:span.end]))
                if re.search(r"#\s*include\b", value):
                    includes.append(i)
            except UnsafeSource:
                malformed_rows.append(i)
        result["fields"][field] = {"nulls": sum(v is None for v in values),
            "missing": sum(field not in r for r in rows),
            "types": dict(sorted(Counter(type(v).__name__ for v in values).items())),
            "string_length_min": min(lengths, default=0), "string_length_max": max(lengths, default=0),
            "annotation_row_indices": annotation_rows, "lexical_failure_row_indices": malformed_rows,
            "annotation_forms": dict(sorted(forms.items())), "include_row_indices": includes}
    return result


def markdown(summary):
    lines = ["# Sanitization audit", "", "| Outcome | Rows |", "| --- | ---: |"]
    for key in ("input_rows", "processed_rows", "accepted", "excluded", "duplicates", "unique_functions", "unique_files"):
        lines.append(f"| {key} | {summary[key]} |")
    lines += ["", "| Exclusion reason | Rows |", "| --- | ---: |"]
    lines += [f"| {k} | {v} |" for k, v in summary["exclusion_reasons"].items()]
    lines += ["", "| GBNF reference status | Rows |", "| --- | ---: |"]
    lines += [f"| {k} | {v} |" for k, v in summary['grammar_statuses'].items()]
    lines += ["", "Reference parse/typecheck and proof: **not_run**. GBNF acceptance is reported separately.",
              "", "Prompt context is deliberately empty; verification context is evaluation-only.",
              "See sample.jsonl for deterministic manual review. Dataset acceptance requires human inspection."]
    return "\n".join(lines) + "\n"


def sample_markdown(examples):
    lines = ["# Deterministic manual-review sample", "", "First 20 examples ordered by content-derived ID. This sample does not approve the dataset."]
    for row in examples:
        # Indentation, rather than fences, safely renders arbitrary source text.
        lines += ["", f"## Row {row['source_row_index']}: {row['function_name']}", "",
                  f"Source: {row['file_name']}; ID: {row['example_id']}", "",
                  f"GBNF: {row['gbnf_status']}; reference verification: not_run; auxiliary annotations removed: {row['removed_annotation_count']}.",
                  "", "Warnings: " + (", ".join(row['warnings']) or "none"), "", "Reference:", ""]
        lines += ["    " + line for line in row['reference_contract'].splitlines()]
        lines += ["", "Model input (prompt context is empty):", ""]
        lines += ["    " + line for line in row['model_input_code'].splitlines()]
    return "\n".join(lines) + "\n"
