"""One target function per row, with the five requested data columns."""
import csv
import json
from pathlib import Path
import re
from .c_lexer import masked, tokens, scan
from .dataset import digest, prepare, versions, write_json, write_rows
from .extract import functions

COLUMNS = (
    "Original",
    "Extracted Includes (if any)",
    "Extracted Function Contract",
    "Extracted function Impl",
    "Extracted Function Impl with in-line annotations (but no function contract)",
    "has_inline_annotations",
)


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def includes(source):
    """Find real include directives, ignoring lookalikes in comments/literals."""
    # Keep literals so quoted include paths survive; a string cannot contain a
    # physical newline in the supported C subset, so it cannot start a directive.
    code = masked(source, literals=False)
    matches = re.finditer(r"^[ \t]*#[ \t]*include\b[^\r\n]*", code, re.M)
    # Trailing comments may contain ACSL; keep this a header-only column.
    return "\n".join(m[0].strip() for m in matches)


def write_table(directory, rows, provenance):
    directory.mkdir(parents=True, exist_ok=True)
    write_rows(directory / "dataset.jsonl", rows)
    with (directory / "dataset.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows({**row, "has_inline_annotations": str(row["has_inline_annotations"]).lower()} for row in rows)
    write_rows(directory / "provenance.jsonl", provenance)


def export_dataset(input_path: Path, out: Path, *, overwrite=False):
    source_path = input_path / "examples.jsonl" if input_path.is_dir() else input_path
    if out.resolve() == source_path.resolve() or out.resolve() in source_path.resolve().parents:
        raise ValueError("export output must not contain the input")
    examples = read_jsonl(source_path)
    if not examples:
        raise ValueError("no accepted examples to export")
    rows, provenance = [], []
    for example in examples:
        original = example["evaluation_original_source"]
        p = example["target_source_offsets"]
        annotated = original[p["function_start"]:p["function_end"]]
        # Compact blank lines in this view without stripping inline annotations.
        annotated = "".join(line for line in re.findall(r"[^\r\n]*(?:\r\n|\r|\n|$)", annotated) if line.strip())
        cleaned = example["function_implementation"]
        target = functions(cleaned)
        if len(target) != 1 or tokens(cleaned) != tokens(annotated):
            raise ValueError(f"example {example['example_id']} does not contain one matching function")
        row = dict(zip(COLUMNS, (
            original[p["contract_start"]:p["function_end"]],
            includes(original), example["reference_contract"], cleaned, annotated,
            any(span.kind == "annotation" for span in scan(annotated)),
        )))
        rows.append(row)
        provenance.append({"row_index": len(rows) - 1, "example_id": example["example_id"],
                           "function_group_id": example["function_group_id"],
                           "function_name": example["function_name"], "file_name": example["file_name"],
                           "source_row_index": example["source_row_index"],
                           "original_record_sha256": example["original_record_sha256"],
                           "row_sha256": digest(row)})
    prepare(out, overwrite)
    write_table(out, rows, provenance)
    write_json(out / "manifest.json", {**versions(), "rows": len(rows), "columns": COLUMNS,
               "rows_sha256": digest(rows), "input_sha256": digest(examples),
               "original_scope": "target contract through end of target definition, from verified source",
               "context_policy": "only original include directives; no invented macros, globals, helper C or ACSL declarations",
               "reference_verification_status": "not_run"})
    return {"exported_rows": len(rows), "columns": list(COLUMNS)}


def validate_inline_flag(row):
    actual = any(s.kind == "annotation" for s in scan(row[COLUMNS[4]]))
    if type(row.get("has_inline_annotations")) is not bool or row["has_inline_annotations"] != actual:
        raise ValueError("has_inline_annotations must be a boolean matching the function annotations")
