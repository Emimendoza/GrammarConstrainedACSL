from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from .audit import inventory, markdown, sample_markdown
from .c_lexer import scan, strip_annotations, tokens, UnsafeSource
from .dataset import digest, load, prepare, versions, write_json, write_rows
from .extract import ExtractionError, match_target, contract_before


def grammar_check(contract, validator, grammar):
    if validator is None:
        return "not_run"
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "contract.acsl"
        path.write_text(contract, encoding="utf-8")
        try:
            result = subprocess.run([str(validator.resolve()), str(grammar.resolve()), str(path)],
                                    capture_output=True, timeout=10, text=True)
            # This upstream tool returns zero for BOTH valid and invalid inputs.
            if result.returncode != 0:
                return "tool_error"
            if result.stdout.startswith("Input string is valid according to the grammar.\n"):
                return "accepted"
            if result.stdout.startswith("Input string is invalid according to the grammar.\n"):
                return "rejected"
            return "tool_error"
        except subprocess.TimeoutExpired:
            return "timeout"


def extract_row(row, index):
    original_hash = digest(row)
    row = {key: value.replace("\r\n", "\n") if isinstance(value, str) else value
           for key, value in row.items()}
    base = {"source_row_index": index, "file_name": row.get("file_name"),
            "original_record_sha256": original_hash, "raw_row_pointer": f"raw_records.jsonl#row={index}"}
    source = row.get("verified_c_file_content")
    implementation = row.get("function_implementation")
    if not source or not implementation:
        raise ExtractionError("missing_source", "verified source and implementation are required")
    warnings = []
    annotation_fields = []
    for key, value in row.items():
        if not isinstance(value, str):
            continue
        if key not in {"verified_c_file_content", "function_implementation", "c_code_snippet", "acsl_snippet", "dependency_acls"}:
            continue
        spans = scan(value)
        if any(s.kind == "annotation" for s in spans):
            annotation_fields.append(key)
    target = match_target(implementation, source)
    span, contract = contract_before(source, target)
    if row.get("c_code_snippet") and tokens(row["c_code_snippet"]) != tokens(implementation):
        warnings.append("c_code_snippet_differs_ignored")
    if row.get("acsl_snippet") and row["acsl_snippet"].strip() != contract:
        warnings.append("acsl_hint_differs_ignored")
    if any(re.search(r"#\s*include", row.get(k) or "") for k in ("acsl_snippet", "dependency_acls")):
        warnings.append("hint_contains_include_ignored")
    original_function = source[target.start:target.end]
    cleaned = strip_annotations(original_function)
    assert not any(s.kind == "annotation" for s in scan(cleaned))
    assert tokens(cleaned) == tokens(original_function)
    # Ordinary comments and string literals may contain ACSL-looking answers.
    # Keep literals intact, but quarantine suspicious material rather than leak it.
    if re.search(r"\b(?:requires|ensures|assigns|behavior)\b|\\(?:result|valid|old)\b", cleaned):
        raise ExtractionError("potential_reference_leakage", "contract-like text remains in target")
    context = source[:span.start] + source[span.end:target.start] + source[target.end:]
    # Do not collapse whitespace inside ACSL string literals for deduplication.
    key = {"function": tokens(cleaned), "contract": contract}
    return {**base, "example_id": digest(key), "function_group_id": digest(tokens(cleaned)),
            "function_name": target.name,
            "function_signature": target.signature, "function_implementation": cleaned,
            "model_input_code": cleaned, "reference_contract": contract,
            "verification_context": context, "prompt_context": "",
            "evaluation_original_source": source,
            "target_source_offsets": {"contract_start": span.start, "contract_end": span.end,
                                      "function_start": target.start, "function_end": target.end},
            "extraction_method": "unique_name_and_exact_C_tokens_with_adjacent_block_contract",
            "extraction_confidence": "safe_subset", "annotation_fields": annotation_fields,
            "removed_annotation_count": sum(s.kind == "annotation" for s in scan(original_function)),
            "sanitization_actions": ["normalize_CRLF_to_LF", "remove_ACSL_and_all_blank_lines_preserve_C_tokens", "withhold_all_context_from_prompt"],
            "warnings": warnings, "reference_verification_status": "not_run"}


def sanitize(input_path: Path, out: Path, report: Path, *, limit=None, strict=False,
             overwrite=False, validator=None, grammar=Path("gbnf/acsl.gbnf")):
    rows = load(input_path)
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")
    # Prevent accidental replacement of raw sources or overlapping output trees.
    source = input_path.resolve()
    destinations = [out.resolve(), report.resolve()]
    if any(d == source or d in source.parents for d in destinations):
        raise ValueError("output cannot contain or replace input")
    if destinations[0] == destinations[1] or any(destinations[i] in destinations[1-i].parents for i in (0, 1)):
        raise ValueError("processed and report directories must be separate")
    for path in (out, report):
        if path.exists() and not overwrite:
            raise ValueError(f"output exists: {path}; choose a new directory or --overwrite")
    if validator and (not validator.is_file() or not grammar.is_file()):
        raise ValueError("validator and grammar must exist")
    prepare(out, overwrite)
    prepare(report, overwrite)
    baseline = inventory(rows)
    write_json(report / "inventory.json", baseline)
    # Snapshot all input records even for a limited exploratory run.
    write_rows(out / "raw_records.jsonl", rows)
    accepted, excluded, audit = [], [], []
    seen = {}
    for index, row in enumerate(rows[:limit]):
        base = {"source_row_index": index, "file_name": row.get("file_name"),
                "original_record_sha256": digest(row), "raw_row_pointer": f"raw_records.jsonl#row={index}"}
        try:
            example = extract_row(row, index)
            key = example["example_id"]
            if key in seen:
                excluded.append({**base, "reason_codes": ["duplicate"], "duplicate_of": key,
                                 "first_source_row_index": seen[key]})
                audit.append({**excluded[-1], "status": "excluded"})
                continue
            seen[key] = index
            example["gbnf_status"] = grammar_check(example["reference_contract"], validator, grammar)
            accepted.append(example)
            audit.append({**base, "status": "accepted", "example_id": key, "warnings": example["warnings"],
                          "annotation_fields": example["annotation_fields"], "method": example["extraction_method"],
                          "gbnf_status": example["gbnf_status"]})
        except (ExtractionError, UnsafeSource) as exc:
            reason = exc.reason if isinstance(exc, ExtractionError) else "unsafe_annotation_removal"
            excluded.append({**base, "reason_codes": [reason], "detail": str(exc)})
            audit.append({**excluded[-1], "status": "excluded"})
    reasons = Counter(reason for r in excluded for reason in r["reason_codes"])
    summary = {"input_rows": len(rows), "processed_rows": len(audit), "unprocessed_rows": len(rows) - len(audit),
               "accepted": len(accepted), "excluded": len(excluded), "duplicates": reasons["duplicate"],
               "unique_functions": len({tokens(r["model_input_code"]) for r in accepted}),
               "unique_files": len({r["file_name"] for r in accepted}),
               "exclusion_reasons": dict(sorted(reasons.items())),
               "grammar_statuses": dict(sorted(Counter(r["gbnf_status"] for r in accepted).items())),
               "warning_counts": dict(sorted(Counter(w for r in accepted for w in r["warnings"]).items())),
               "functions_with_auxiliary_annotations_removed": sum(r["removed_annotation_count"] > 0 for r in accepted),
               "reference_verification_status": "not_run"}
    assert summary["processed_rows"] == summary["accepted"] + summary["excluded"]
    write_rows(out / "examples.jsonl", accepted)
    write_rows(out / "excluded.jsonl", excluded)
    write_rows(out / "audit.jsonl", audit)
    write_json(out / "summary.json", summary)
    write_json(report / "summary.json", summary)
    (report / "audit.md").write_text(markdown(summary), encoding="utf-8")
    sample = sorted(accepted, key=lambda r: r["example_id"])[:20]
    write_rows(report / "sample.jsonl", sample)
    (report / "sample.md").write_text(sample_markdown(sample), encoding="utf-8")
    write_rows(report / "grammar_failures.jsonl", [r for r in accepted if r["gbnf_status"] not in ("accepted", "not_run")])
    manifest = {**versions(), "input_rows_sha256": digest(rows), "limit": limit,
                "strict": strict, "normalization": "ACSL replaced with token separators; annotation-only and all blank lines removed, including blank comment lines; annotation-tail whitespace trimmed; nonblank C/comment text and CRLF normalized to LF; offsets refer to LF-normalized evaluation_original_source",
                "grammar_sha256": hashlib.sha256(grammar.read_bytes()).hexdigest() if grammar.exists() else None,
                "validator_sha256": hashlib.sha256(validator.read_bytes()).hexdigest() if validator else None}
    raw_manifest = input_path / "manifest.json" if input_path.is_dir() else input_path.parent / "manifest.json"
    if raw_manifest.exists():
        manifest["upstream_manifest"] = json.loads(raw_manifest.read_text())
    write_json(out / "manifest.json", manifest)
    return summary, bool(strict and excluded)
