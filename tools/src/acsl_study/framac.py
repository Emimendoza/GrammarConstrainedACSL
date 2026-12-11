"""Frama-C parsing/typechecking of the exact includes + contract + target layout.

This does not launch WP or claim proof of a postcondition.
"""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
from .dataset import digest, prepare, versions, write_json, write_rows
from .export import COLUMNS, read_jsonl, validate_inline_flag, write_table

FLAGS = ["-no-autoload-plugins", "-machdep", "x86_64", "-kernel-warn-key", "*=abort"]


def reconstruction(row, inline=False):
    return "\n".join(part.rstrip("\r\n") for part in
                     (row[COLUMNS[1]], row[COLUMNS[2]], row[COLUMNS[4 if inline else 3]])
                     if part) + "\n"


def run_process(command, timeout, *, env=None):
    # Kill the process group on timeout, including any compiler subprocess.
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          start_new_session=True, env=env) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            timed_out = True
    return process.returncode, stdout.decode("utf-8", errors="replace"), stderr.decode("utf-8", errors="replace"), timed_out


def rejection_reason(output):
    lower = output.lower()
    if any(s in lower for s in ("no such file", "preprocessing failed", "preprocessing command failed", "cannot find include")):
        return "preprocessing_or_missing_header"
    if any(s in lower for s in ("unbound", "undeclared", "unresolved", "cannot resolve variable", "implicit-function-declaration", "unknown type", "unknown identifier")):
        return "missing_dependency_or_declaration"
    if "obsolete acsl construct" in lower:
        return "obsolete_acsl_construct"
    if "found two contracts" in lower:
        return "header_contract_merge_warning"
    if "falls-through" in lower:
        return "missing_return_warning"
    if "annot-error" in lower:
        return "annotation_parse_or_type_error"
    return "c_parse_type_error_or_strict_warning"


def validate_dataset(input_path: Path, out: Path, report: Path, *, frama_c="frama-c",
                     timeout=30.0, jobs=4, overwrite=False):
    if timeout <= 0 or jobs < 1:
        raise ValueError("timeout and jobs must be positive")
    executable = shutil.which(str(frama_c))
    if not executable:
        raise ValueError(f"Frama-C executable not found: {frama_c}; run make frama-c-install or set FRAMAC")
    executable = str(Path(executable).resolve())
    code, version_out, version_err, expired = run_process([executable, "-version"], timeout)
    if expired or code != 0 or not re.search(r"\b33\.0\b", version_out):
        raise ValueError(f"Frama-C 33.0 required; version probe returned {version_out!r} {version_err!r}")
    rows = read_jsonl(input_path / "dataset.jsonl")
    provenance = read_jsonl(input_path / "provenance.jsonl")
    if len(rows) != len(provenance) or not rows:
        raise ValueError("export rows and provenance must be nonempty and aligned")
    ids = set()
    for index, (row, meta) in enumerate(zip(rows, provenance)):
        if set(row) != set(COLUMNS) or type(row.get("has_inline_annotations")) is not bool or digest(row) != meta["row_sha256"]:
            raise ValueError("export schema or provenance checksum mismatch")
        if (not re.fullmatch(r"[0-9a-f]{64}", meta["example_id"])
                or meta["example_id"] in ids or meta["row_index"] != index):
            raise ValueError("export provenance IDs or row order are invalid")
        validate_inline_flag(row)
        ids.add(meta["example_id"])
    paths = [input_path.resolve(), out.resolve(), report.resolve()]
    if any(a == b or a in b.parents or b in a.parents for i, a in enumerate(paths) for b in paths[i + 1:]):
        raise ValueError("input, validated output and report directories must not overlap")
    for path in (out, report):
        if path.exists() and not overwrite:
            raise ValueError(f"output exists: {path}; use --overwrite")
    prepare(out, overwrite)
    prepare(report, overwrite)
    source_dir = report / "sources"
    source_dir.mkdir(exist_ok=True)
    tasks = []
    for index, (row, meta) in enumerate(zip(rows, provenance)):
        for inline in (False, True):
            variant = "with_inline" if inline else "without_inline"
            source = reconstruction(row, inline)
            relative = Path("sources") / f"{meta['example_id']}.{variant}.c"
            (report / relative).write_text(source, encoding="utf-8")
            tasks.append((index, meta, variant, source, relative, inline and not row["has_inline_annotations"]))

    def check(task):
        index, meta, variant, source, relative, skip = task
        command = [executable, *FLAGS, str((report / relative).resolve())]
        returncode, stdout, stderr, expired = (None, "", "", False) if skip else run_process(command, timeout)
        status = "skipped" if skip else "timeout" if expired else "parse_ok" if returncode == 0 else "tool_error" if returncode < 0 else "rejected"
        reason = None if status in ("parse_ok", "skipped") else status if status != "rejected" else rejection_reason(stdout + stderr)
        return {"row_index": index, "example_id": meta["example_id"], "source_row_index": meta["source_row_index"],
                "function_name": meta["function_name"], "variant": variant, "status": status, "has_inline_annotations": rows[index]["has_inline_annotations"], "skip_reason": "no_inline_annotations" if skip else None,
                "reason": reason, "returncode": returncode, "source_path": str(relative),
                "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                "command": [] if skip else command, "executed": not skip, "stdout": stdout, "stderr": stderr,
                "proof_status": "not_run"}

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(check, tasks))
    accepted = [i for i in range(len(rows)) if all(r["status"] in ("parse_ok", "skipped") for r in results[2*i:2*i+2])]
    write_table(out, [rows[i] for i in accepted],
                [{**provenance[i], "candidate_row_index": i, "row_index": j} for j, i in enumerate(accepted)])
    write_rows(report / "results.jsonl", results)
    summary = {"candidate_rows": len(rows), "checks": sum(r["status"] != "skipped" for r in results), "variant_records": len(results), "both_pass": len(accepted),
               "excluded_from_validated": len(rows) - len(accepted),
               "variants": {v: dict(sorted(Counter(r["status"] for r in results if r["variant"] == v).items()))
                            for v in ("without_inline", "with_inline")},
               "failure_reasons": dict(sorted(Counter(r["reason"] for r in results if r["reason"]).items())),
               "excluded_row_reasons": dict(sorted(Counter(reason for i in range(len(rows))
                    for reason in {r["reason"] for r in results[2*i:2*i+2] if r["reason"]}).items())),
               "frama_c_version": version_out.strip(), "proof_status": "not_run"}
    write_json(report / "summary.json", summary)
    write_json(out / "manifest.json", {**versions(), **summary, "columns": COLUMNS,
               "input_rows_sha256": digest(rows), "validated_rows_sha256": digest([rows[i] for i in accepted]),
               "frama_c_executable": executable, "frama_c_executable_sha256": hashlib.sha256(Path(executable).read_bytes()).hexdigest(),
               "flags": FLAGS, "timeout_seconds": timeout, "jobs": jobs,
               "acceptance": "both exact reconstructions parse/typecheck with all kernel warnings fatal; no proof attempted"})
    lines = ["# Frama-C reconstruction checks", "", f"Frama-C: {version_out.strip()}", "",
             f"Candidate rows: {len(rows)}; checks: {len(results)}; both pass: {len(accepted)}.", "",
             "Only extracted includes, target contract and target function are supplied.",
             "All kernel warnings are fatal. These checks do not prove function contracts.", "",
             "| Source row | Function | Without inline | With inline |", "| ---: | --- | --- | --- |"]
    for i, meta in enumerate(provenance):
        first, second = results[2*i:2*i+2]
        lines.append(f"| {meta['source_row_index']} | {meta['function_name']} | {first['status']} ({first['reason'] or 'ok'}) | {second['status']} ({second['reason'] or 'ok'}) |")
    (report / "audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary
